"""Explicit Vercel submissions for the Factory Dashboard (ADR 0203)."""

from __future__ import annotations

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import INSTANCE_ROLES, VercelApiError
from sandbox.vercel._dashboards import DATASET, SCOPE, VercelDashboardsService, basic_auth
from sandbox.vercel._errors import VercelPreCliError
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import SourceDeployment
from sandbox.vercel._source_store import SourceArchiveStore

pytestmark = pytest.mark.slow_sandbox

COMMIT = "a" * 40
OTHER = "b" * 40
PROJECT = "prj-dashboard"
READY = {PROJECT: "READY"}


class FakeApi:
    """The REST calls a release and refresh may make; a Git or project lookup fails."""

    def __init__(self):
        self.env_sets: list[tuple[str, str, str]] = []
        self.rows: dict[str, list[dict]] = {PROJECT: []}
        self.states: dict[str, dict] = {}
        self.deployments_calls: list[str] = []
        self.deployment_calls: list[str] = []
        self.provider_error: Exception | None = None
        self.project_calls = 0

    def set_project_env(self, project_id, key, value):
        self.env_sets.append((project_id, key, value))

    def set_instance_role(self, project_id, environment):
        self.env_sets.append((project_id, "FACTORY_INSTANCE_ROLE", INSTANCE_ROLES[environment]))

    def deployments(self, project_id, *, limit=20, target="production"):
        self.deployments_calls.append(project_id)
        return list(self.rows.get(project_id, []))

    def deployment(self, deployment_id):
        self.deployment_calls.append(deployment_id)
        if self.provider_error is not None:
            raise self.provider_error
        return dict(self.states[deployment_id])

    def project(self, project_id):
        self.project_calls += 1
        raise AssertionError("a dashboard release must not look up the project or its Git link")

    def create_deployment(self, **kwargs):
        raise AssertionError("a dashboard release must not create a gitSource deployment")


class FakeSource:
    """The Vercel CLI source-upload seam for one pinned commit."""

    def __init__(self, api: FakeApi, *, states: dict[str, str] | None = None,
                 error: VercelError | None = None):
        self.api = api
        self.states = states or {}
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def __call__(self, commit: str, project_id: str) -> SourceDeployment:
        self.calls.append((commit, project_id))
        if self.error is not None:
            raise self.error
        identifier = f"dpl-{project_id}"
        state = self.states.get(project_id, "QUEUED")
        url = f"{project_id}-abc.vercel.app"
        self.api.states[identifier] = {"id": identifier, "url": url, "readyState": state}
        return SourceDeployment(id=identifier, url=url, state=state)


class FakeHealth:
    """The production-domain probe for the Factory Dashboard."""

    def __init__(self, *, dashboard: str = COMMIT, error: str | None = None):
        self.dashboard = dashboard
        self.error = error
        self.calls: list[tuple[str, tuple[str, str] | None]] = []

    def __call__(self, url: str, auth: tuple[str, str] | None):
        self.calls.append((url, auth))
        if self.error is not None:
            raise RuntimeError(self.error)
        if url.endswith("/api/health"):
            return {"dashboard_commit": self.dashboard}
        raise AssertionError(f"unexpected production health URL: {url}")


class Harness:
    """The service under test plus the scripted provider, source, and health seams."""

    def __init__(self, tmp_path, *, env: dict[str, str] | None = None, auth: tuple[str, str] | None = None,
                 states: dict[str, str] | None = None, source_error: VercelError | None = None,
                 health: FakeHealth | None = None):
        self.api = FakeApi()
        self.source = FakeSource(self.api, states=states, error=source_error)
        self.health = health or FakeHealth()
        values = {
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECT,
            "APPS_BASE_DOMAIN": "apps.example.com",
        }
        if env is not None:
            values = dict(env)
        self.snapshots = ProviderSnapshotStore(tmp_path / "factory.db")
        self.service = VercelDashboardsService(
            self.snapshots,
            lambda: {"team_id": None},
            lambda: "token",
            env=values,
            api_factory=lambda token, *, team_id=None: self.api,
            health=self.health,
            source_upload=self.source,
            auth=auth,
        )


def test_deploy_uploads_the_pinned_commit_for_the_dashboard(tmp_path):
    harness = Harness(tmp_path)

    saved = harness.service.deploy(COMMIT)

    assert harness.source.calls == [(COMMIT, PROJECT)]
    assert sorted(harness.api.env_sets) == [
        (PROJECT, "FACTORY_INSTANCE_ROLE", "live"),
        (PROJECT, "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
    ]
    assert harness.api.project_calls == 0
    assert harness.api.deployment_calls == []
    assert saved["available"] is True
    assert saved["data"]["commit"] == COMMIT
    assert saved["data"]["complete"] is False
    assert saved["data"]["deployments"] == {
        "dashboard": {
            "id": "dpl-prj-dashboard",
            "url": "https://prj-dashboard-abc.vercel.app",
            "state": "QUEUED",
            "verified": False,
            "health_commit": None,
        },
    }
    assert harness.snapshots.read(DATASET, SCOPE)["payload"] == saved["data"]


def test_a_pre_cli_source_failure_records_a_failed_attempt_and_retries_without_recovery(tmp_path):
    failure = VercelPreCliError(
        f"No source archive for {COMMIT} was uploaded. Upload the pinned commit's archive to "
        f"/api/vercel/source/{COMMIT}, then retry the release.",
        status=409,
    )
    harness = Harness(tmp_path, source_error=failure)

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT)

    assert error.value is failure
    row = harness.snapshots.read(DATASET, SCOPE)
    assert row is not None
    data = row["payload"]
    assert data["commit"] == COMMIT
    assert data["deployments"] == {}
    assert data["complete"] is False
    assert data["target_kinds"] == ["dashboard"]
    attempt = data["submission_attempts"]["dashboard"]
    assert attempt["commit"] == COMMIT
    assert attempt["state"] == "failed"
    assert str(failure) in attempt["error"]
    status = harness.service.status()
    assert status["available"] is True
    assert status["error"] == str(failure)
    assert status["attempted_at"] is not None

    harness.source.error = None
    retried = harness.service.deploy(COMMIT)

    assert harness.source.calls == [(COMMIT, PROJECT), (COMMIT, PROJECT)]
    assert retried["data"]["submission_attempts"] == {}
    assert retried["data"]["deployments"]["dashboard"]["id"] == "dpl-prj-dashboard"


def test_a_missing_source_archive_records_a_failed_attempt_and_does_not_require_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv("VERCEL_CLI", "vercel")
    repository = tmp_path / "checkout"
    repository.mkdir()
    snapshots = ProviderSnapshotStore(tmp_path / "factory.db")
    api = FakeApi()
    service = VercelDashboardsService(
        snapshots,
        lambda: {"team_id": None},
        lambda: "token",
        env={
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECT,
            "APPS_BASE_DOMAIN": "apps.example.com",
        },
        api_factory=lambda token, *, team_id=None: api,
        repository_root=repository,
        sources=SourceArchiveStore(tmp_path / "staged"),
        auth=None,
    )

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT)

    assert error.value.status == 409
    assert "No source archive" in str(error.value)
    attempt = service.status()["data"]["submission_attempts"]["dashboard"]
    assert attempt["state"] == "failed"
    assert "No source archive" in attempt["error"]

    with pytest.raises(VercelError) as retry:
        service.deploy(COMMIT)

    assert retry.value.status == 409
    assert "No source archive" in str(retry.value)
    assert "explicit recovery" not in str(retry.value)
    assert service.status()["data"]["submission_attempts"]["dashboard"]["state"] == "failed"


def test_record_saves_the_matching_production_deployment_until_refresh(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows[PROJECT] = [
        {"uid": "dpl-newer", "url": "newer.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": OTHER}},
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    harness.api.states = {
        "dpl-dashboard": {"id": "dpl-dashboard", "url": "dashboard-abc.vercel.app", "readyState": "READY"},
    }

    saved = harness.service.record(COMMIT)

    assert saved["data"]["commit"] == COMMIT
    assert saved["data"]["complete"] is False
    assert saved["data"]["deployments"]["dashboard"] == {
        "id": "dpl-dashboard",
        "url": "https://dashboard.vercel.app",
        "state": "READY",
        "verified": False,
        "health_commit": None,
    }
    assert harness.api.deployments_calls == [PROJECT]
    assert harness.source.calls == []

    refreshed = harness.service.refresh()
    assert refreshed["error"] is None
    assert refreshed["data"]["complete"] is True


def test_record_refuses_a_commit_with_no_matching_deployment(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows[PROJECT] = [
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": OTHER}},
    ]

    with pytest.raises(VercelError) as error:
        harness.service.record(COMMIT)

    assert error.value.status == 404
    assert "factoryCommit" in str(error.value)
    assert harness.snapshots.read(DATASET, SCOPE) is None


def test_refresh_probes_the_production_domain_with_basic_auth(tmp_path):
    auth = ("operator", "secret")
    harness = Harness(tmp_path, auth=auth, states=READY)
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    assert harness.health.calls == [("https://apps.example.com/api/health", auth)]
    assert refreshed["error"] is None
    assert refreshed["data"]["complete"] is True
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is True


def test_refresh_completes_only_with_ready_state_and_pinned_commit(tmp_path):
    harness = Harness(tmp_path, states=READY, health=FakeHealth(dashboard=OTHER))
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is False
    assert refreshed["data"]["complete"] is False


def test_a_non_ready_provider_state_keeps_the_release_incomplete(tmp_path):
    harness = Harness(tmp_path, states={PROJECT: "BUILDING"})
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    assert refreshed["data"]["deployments"]["dashboard"]["state"] == "BUILDING"
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is False
    assert harness.health.calls == []
    assert refreshed["data"]["complete"] is False


@pytest.mark.parametrize("failure", ["provider", "health"])
def test_refresh_failure_retains_the_saved_submission(tmp_path, failure):
    harness = Harness(tmp_path, states=READY)
    deployed = harness.service.deploy(COMMIT)
    if failure == "provider":
        harness.api.provider_error = VercelApiError("provider unavailable", status=503)
        expected = "provider unavailable"
    else:
        harness.health.error = "health endpoint unavailable"
        expected = "health endpoint unavailable"

    failed = harness.service.refresh()

    assert failed["available"] is True
    assert failed["data"] == deployed["data"]
    assert failed["data"]["commit"] == COMMIT
    assert failed["refreshed_at"] == deployed["refreshed_at"]
    assert failed["attempted_at"] is not None
    assert expected in failed["error"]


def test_refresh_requires_the_base_domain_for_production_checks(tmp_path):
    env = {"FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECT}
    harness = Harness(tmp_path, env=env, states=READY)
    deployed = harness.service.deploy(COMMIT)

    with pytest.raises(VercelError) as error:
        harness.service.refresh()

    assert error.value.status == 503
    assert "APPS_BASE_DOMAIN" in str(error.value)
    assert harness.health.calls == []
    assert harness.api.deployment_calls == []
    assert harness.service.status()["data"] == deployed["data"]
    assert harness.service.status()["error"] is None


def test_the_service_resolves_the_basic_auth_pair_from_its_environment(tmp_path):
    env = {
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECT,
        "APPS_BASE_DOMAIN": "apps.example.com",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "secret",
    }
    harness = Harness(tmp_path, env=env, states=READY)

    assert harness.service.auth == ("operator", "secret")
    harness.service.deploy(COMMIT)
    harness.service.refresh()

    assert {auth for _url, auth in harness.health.calls} == {("operator", "secret")}


def test_a_partial_basic_auth_pair_is_not_sent():
    assert basic_auth({"WEB_UI_USERNAME": "operator"}) is None
    assert basic_auth({"WEB_UI_PASSWORD": "secret"}) is None
    assert basic_auth({"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "secret"}) == (
        "operator",
        "secret",
    )


def test_deploy_persists_the_dashboard_input_marker(tmp_path):
    harness = Harness(tmp_path, states=READY)
    marker = "c" * 64

    saved = harness.service.deploy(COMMIT, input_fingerprints={"dashboard": marker})

    assert saved["data"]["input_fingerprints"] == {"dashboard": marker}
    assert harness.service.refresh()["data"]["input_fingerprints"] == {"dashboard": marker}


def test_an_unmarked_release_clears_the_previous_marker_and_invalid_markers_are_refused(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.service.deploy(COMMIT, input_fingerprints={"dashboard": "c" * 64})

    replaced = harness.service.deploy(OTHER)
    assert "dashboard" not in replaced["data"].get("input_fingerprints", {})

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT, input_fingerprints={"dashboard": "short"})
    assert error.value.status == 400
    with pytest.raises(VercelError) as unknown:
        harness.service.deploy(COMMIT, input_fingerprints={"wrong": "d" * 64})
    assert unknown.value.status == 400


def test_record_saves_the_supplied_input_marker(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows[PROJECT] = [
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    saved = harness.service.record(COMMIT, input_fingerprints={"dashboard": "c" * 64})
    assert saved["data"]["input_fingerprints"] == {"dashboard": "c" * 64}
