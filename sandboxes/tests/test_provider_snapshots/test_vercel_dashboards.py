"""Explicit Vercel submissions for the two dashboards (ADR 0203)."""

from __future__ import annotations

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import INSTANCE_ROLES, VercelApiError
from sandbox.vercel._dashboards import DATASET, SCOPE, VercelDashboardsService, basic_auth
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import SourceDeployment

COMMIT = "a" * 40
OTHER = "b" * 40
PROJECTS = {"dashboard": "prj-dashboard", "deployer": "prj-deployer"}
READY = {"prj-dashboard": "READY", "prj-deployer": "READY"}


class FakeApi:
    """The REST calls a release and refresh may make; a Git or project lookup fails."""

    def __init__(self):
        self.env_sets: list[tuple[str, str, str]] = []
        self.rows: dict[str, list[dict]] = {project: [] for project in PROJECTS.values()}
        self.states: dict[str, dict] = {}
        self.deployments_calls: list[str] = []
        self.deployments_targets: list[str] = []
        self.deployment_calls: list[str] = []
        self.provider_error: Exception | None = None
        self.project_calls = 0

    def set_project_env(self, project_id, key, value):
        self.env_sets.append((project_id, key, value))

    def set_instance_role(self, project_id, environment):
        self.env_sets.append((project_id, "FACTORY_INSTANCE_ROLE", INSTANCE_ROLES[environment]))

    def deployments(self, project_id, *, limit=20, target="production"):
        self.deployments_calls.append(project_id)
        self.deployments_targets.append(target)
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
                 error: VercelError | None = None,
                 errors: dict[str, VercelError] | None = None):
        self.api = api
        self.states = states or {}
        self.error = error
        self.errors = dict(errors or {})
        self.calls: list[tuple[str, str]] = []

    def __call__(self, commit: str, project_id: str) -> SourceDeployment:
        self.calls.append((commit, project_id))
        failure = self.errors.pop(project_id, None) or self.error
        if failure is not None:
            raise failure
        identifier = f"dpl-{project_id}"
        state = self.states.get(project_id, "QUEUED")
        url = f"{project_id}-abc.vercel.app"
        self.api.states[identifier] = {"id": identifier, "url": url, "readyState": state}
        return SourceDeployment(id=identifier, url=url, state=state)


class FakeHealth:
    """The production-domain probe; its path selects which dashboard answered."""

    def __init__(self, *, dashboard: str = COMMIT, deployer: str = COMMIT, error: str | None = None):
        self.dashboard = dashboard
        self.deployer = deployer
        self.error = error
        self.calls: list[tuple[str, tuple[str, str] | None]] = []

    def __call__(self, url: str, auth: tuple[str, str] | None):
        self.calls.append((url, auth))
        if self.error is not None:
            raise RuntimeError(self.error)
        if url.endswith("/api/health"):
            return {"dashboard_commit": self.dashboard}
        if url.endswith("/api/status"):
            return {"deployer_commit": self.deployer}
        raise AssertionError(f"unexpected production health URL: {url}")


class Harness:
    """The service under test plus the scripted provider, source, and health seams."""

    def __init__(self, tmp_path, *, env: dict[str, str] | None = None, auth: tuple[str, str] | None = None,
                 states: dict[str, str] | None = None, source_error: VercelError | None = None,
                 source_errors: dict[str, VercelError] | None = None, health: FakeHealth | None = None):
        self.api = FakeApi()
        self.source = FakeSource(self.api, states=states, error=source_error, errors=source_errors)
        self.health = health or FakeHealth()
        values = {
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECTS["dashboard"],
            "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": PROJECTS["deployer"],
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


def test_host_cli_release_falls_back_to_github_outside_a_checkout(tmp_path, monkeypatch):
    # The host CLI has no upload store, so a commit missing from its checkout is still fetched from GitHub (#782).
    from sandbox.vercel import _source_store

    calls = []
    monkeypatch.setattr(
        _source_store,
        "export_github_commit",
        lambda commit, destination, *, token, org: calls.append(
            (commit, destination, token, org)
        ),
    )
    destination = tmp_path / "export"
    exporter = _source_store.release_exporter(tmp_path, {"GH_TOKEN": "gh", "GH_ORG_NAME": "org"}, None)

    exporter(COMMIT, destination)

    assert calls == [(COMMIT, destination, "gh", "org")]


def test_deploy_uploads_the_pinned_commit_for_both_unlinked_projects(tmp_path):
    harness = Harness(tmp_path)

    saved = harness.service.deploy(COMMIT)

    assert harness.source.calls == [(COMMIT, PROJECTS["dashboard"]), (COMMIT, PROJECTS["deployer"])]
    assert sorted(harness.api.env_sets) == [
        ("prj-dashboard", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-dashboard", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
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
        "deployer": {
            "id": "dpl-prj-deployer",
            "url": "https://prj-deployer-abc.vercel.app",
            "state": "QUEUED",
            "verified": False,
            "health_commit": None,
        },
    }
    assert harness.snapshots.read(DATASET, SCOPE)["payload"] == saved["data"]


def test_a_source_upload_failure_records_an_uncertain_attempt_without_a_deployment(tmp_path):
    failure = VercelError("The Vercel CLI could not deploy the dashboard.", status=502)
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
    assert data["target_kinds"] == ["dashboard", "deployer"]
    attempt = data["submission_attempts"]["dashboard"]
    assert attempt["commit"] == COMMIT
    assert attempt["state"] == "uncertain"
    assert str(failure) in attempt["error"]
    status = harness.service.status()
    assert status["available"] is True
    assert status["error"] == str(failure)
    assert status["attempted_at"] is not None


def test_record_saves_the_matching_production_deployments_until_refresh(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows["prj-dashboard"] = [
        {"uid": "dpl-newer", "url": "newer.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": OTHER}},
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    harness.api.rows["prj-deployer"] = [
        {"uid": "dpl-deployer", "url": "deployer.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    harness.api.states = {
        "dpl-dashboard": {"id": "dpl-dashboard", "url": "dashboard-abc.vercel.app", "readyState": "READY"},
        "dpl-deployer": {"id": "dpl-deployer", "url": "deployer-abc.vercel.app", "readyState": "READY"},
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
    assert saved["data"]["deployments"]["deployer"]["id"] == "dpl-deployer"
    assert saved["data"]["deployments"]["deployer"]["url"] == "https://deployer.vercel.app"
    assert sorted(harness.api.deployments_calls) == ["prj-dashboard", "prj-deployer"]
    assert set(harness.api.deployments_targets) == {"production"}
    assert harness.source.calls == []

    refreshed = harness.service.refresh()
    assert refreshed["error"] is None
    assert refreshed["data"]["complete"] is True


def test_record_refuses_a_commit_with_no_matching_deployment(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows["prj-dashboard"] = [
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    harness.api.rows["prj-deployer"] = [
        {"uid": "dpl-deployer", "url": "deployer.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": OTHER}},
    ]

    with pytest.raises(VercelError) as error:
        harness.service.record(COMMIT)

    assert error.value.status == 404
    assert "factoryCommit" in str(error.value)
    assert harness.snapshots.read(DATASET, SCOPE) is None


def test_refresh_probes_the_production_domains_with_basic_auth(tmp_path):
    auth = ("operator", "secret")
    harness = Harness(tmp_path, auth=auth, states=READY)
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    assert harness.health.calls == [
        ("https://apps.example.com/api/health", auth),
        ("https://deploy.apps.example.com/api/status", auth),
    ]
    requested = [url for url, _ in harness.health.calls]
    assert not any(".vercel.app" in url for url in requested)
    saved_urls = [item["url"] for item in refreshed["data"]["deployments"].values()]
    assert saved_urls == [
        "https://prj-dashboard-abc.vercel.app",
        "https://prj-deployer-abc.vercel.app",
    ]
    assert refreshed["error"] is None
    assert refreshed["data"]["complete"] is True


def test_refresh_completes_only_with_ready_states_and_both_pinned_commits(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    deployments = refreshed["data"]["deployments"]
    assert [item["state"] for item in deployments.values()] == ["READY", "READY"]
    assert [item["health_commit"] for item in deployments.values()] == [COMMIT, COMMIT]
    assert [item["verified"] for item in deployments.values()] == [True, True]
    assert refreshed["data"]["complete"] is True


def test_a_deployer_commit_mismatch_keeps_the_release_incomplete(tmp_path):
    harness = Harness(tmp_path, states=READY, health=FakeHealth(deployer=OTHER))
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    deployments = refreshed["data"]["deployments"]
    assert deployments["dashboard"]["verified"] is True
    assert deployments["deployer"]["health_commit"] == OTHER
    assert deployments["deployer"]["verified"] is False
    assert refreshed["data"]["complete"] is False


def test_a_non_ready_provider_state_keeps_the_release_incomplete(tmp_path):
    harness = Harness(tmp_path, states={"prj-dashboard": "READY", "prj-deployer": "BUILDING"})
    harness.service.deploy(COMMIT)

    refreshed = harness.service.refresh()

    deployments = refreshed["data"]["deployments"]
    assert deployments["deployer"]["state"] == "BUILDING"
    assert deployments["deployer"]["health_commit"] is None
    assert deployments["deployer"]["verified"] is False
    assert [url for url, _ in harness.health.calls] == ["https://apps.example.com/api/health"]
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
    env = {
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECTS["dashboard"],
        "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": PROJECTS["deployer"],
    }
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
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECTS["dashboard"],
        "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": PROJECTS["deployer"],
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


def test_partial_release_preserves_unchanged_dashboard_and_verifies_per_kind_commits(tmp_path):
    harness = Harness(tmp_path, states=READY, health=FakeHealth(dashboard=OTHER, deployer=COMMIT))
    harness.service.deploy(OTHER)

    saved = harness.service.deploy(COMMIT, kinds=["deployer"])

    assert harness.source.calls == [
        (OTHER, PROJECTS["dashboard"]), (OTHER, PROJECTS["deployer"]),
        (COMMIT, PROJECTS["deployer"]),
    ]
    assert sorted(harness.api.env_sets) == [
        ("prj-dashboard", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-dashboard", "NEXT_PUBLIC_DASHBOARD_COMMIT", OTHER),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", OTHER),
    ]
    assert saved["data"]["complete"] is False
    refreshed = harness.service.refresh()
    assert refreshed["data"]["complete"] is True
    assert refreshed["data"]["deployment_commits"] == {"dashboard": OTHER, "deployer": COMMIT}
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is True
    assert refreshed["data"]["deployments"]["deployer"]["verified"] is True


def test_an_explicit_kind_release_only_touches_that_dashboard_when_no_record_exists(tmp_path):
    harness = Harness(tmp_path, states=READY)

    saved = harness.service.deploy(COMMIT, kinds=["deployer"])

    assert harness.source.calls == [(COMMIT, PROJECTS["deployer"])]
    assert harness.api.env_sets == [
        ("prj-deployer", "FACTORY_INSTANCE_ROLE", "live"),
        ("prj-deployer", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT),
        ("prj-deployer", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT", ""),
    ]
    assert set(saved["data"]["deployments"]) == {"deployer"}
    assert saved["data"]["deployment_commits"] == {"deployer": COMMIT}


def test_explicit_refresh_only_probes_the_requested_kind(tmp_path):
    harness = Harness(tmp_path, states=READY, health=FakeHealth(dashboard=COMMIT, deployer=OTHER))
    harness.service.deploy(OTHER)

    refreshed = harness.service.refresh(kinds=["deployer"])

    assert refreshed["error"] is None
    assert refreshed["data"]["deployments"]["deployer"]["verified"] is True
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is False
    assert len(harness.health.calls) == 1
    assert harness.health.calls[0][0].endswith("/api/status")


def test_deploy_persists_dashboard_and_deployer_input_markers_per_kind(tmp_path):
    harness = Harness(tmp_path, states=READY)
    dashboard_fp = "c" * 64
    deployer_fp = "d" * 64

    first = harness.service.deploy(COMMIT, kinds=["dashboard"], input_fingerprints={"dashboard": dashboard_fp})
    second = harness.service.deploy(OTHER, kinds=["deployer"], input_fingerprints={"deployer": deployer_fp})

    assert first["data"]["input_fingerprints"] == {"dashboard": dashboard_fp}
    assert second["data"]["input_fingerprints"] == {"dashboard": dashboard_fp, "deployer": deployer_fp}
    refreshed = harness.service.refresh()
    assert refreshed["data"]["input_fingerprints"] == {
        "dashboard": dashboard_fp, "deployer": deployer_fp,
    }


def test_a_new_unmarked_release_clears_a_previous_selected_marker_and_invalid_markers_are_refused(tmp_path):
    harness = Harness(tmp_path, states=READY)
    harness.service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": "d" * 64})

    replaced = harness.service.deploy(OTHER, kinds=["deployer"])
    assert "deployer" not in replaced["data"].get("input_fingerprints", {})

    with pytest.raises(VercelError) as error:
        harness.service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": "short"})
    assert error.value.status == 400
    with pytest.raises(VercelError) as unknown:
        harness.service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"wrong": "d" * 64})
    assert unknown.value.status == 400


def test_record_saves_supplied_input_markers(tmp_path):
    harness = Harness(tmp_path)
    harness.api.rows["prj-dashboard"] = [
        {"uid": "dpl-dashboard", "url": "dashboard.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    harness.api.rows["prj-deployer"] = [
        {"uid": "dpl-deployer", "url": "deployer.vercel.app", "readyState": "READY",
         "meta": {"factoryCommit": COMMIT}},
    ]
    saved = harness.service.record(
        COMMIT,
        input_fingerprints={"dashboard": "c" * 64, "deployer": "d" * 64},
    )
    assert saved["data"]["input_fingerprints"] == {"dashboard": "c" * 64, "deployer": "d" * 64}
