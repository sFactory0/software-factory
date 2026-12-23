"""Deploy Preview Factory: the staging job's saved steps, Refresh gates, web retirement, and the Vercel release (ADR 0212).

Every test uses fakes. Nothing reaches the network, Vercel, Docker, or a Factory Host.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox import staging_deploy
from sandbox.deployment_host._store import DeploymentStore
from sandbox.factory_instance import require_preview_identity
from sandbox.deployments._progress import WaitingCheckpoint
from sandbox.preview_release import PreviewRelease, PreviewState
from sandbox.vercel._alias import AliasResult

COMMIT = "e" * 40
PROJECT = "prj_factory_dashboard"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    host_store = DeploymentStore(root_dir=tmp_path)
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    return host_store


@pytest.fixture(autouse=True)
def headless(monkeypatch):
    monkeypatch.setattr(staging_deploy, "ensure_headless_ssh_config", lambda: None)


def _config() -> dict[str, str]:
    return {
        "GH_TOKEN": "ghp_super_secret_token",
        "GH_ORG_NAME": "example",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "APPS_BASE_DOMAIN": "apps.example.com",
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": PROJECT,
    }


def _checkout(dest: Path, _commit: str, _values: dict[str, str]) -> Path:
    dest.mkdir(parents=True)
    return dest


class FakePreview:
    """Records every Vercel step in order, so a test can assert the sequence and the number of submissions."""

    def __init__(self, events: list[str], *, states=("READY",), alias_state="aliased", release_error=None):
        self.events = events
        self.states = list(states)
        self.alias_state = alias_state
        self.release_error = release_error

    def release(self, commit: str) -> PreviewRelease:
        self.events.append(f"release:{commit[:7]}")
        if self.release_error is not None:
            raise self.release_error
        return PreviewRelease(deployment_id="dpl_123", url="factory-dashboard-abc.vercel.app", state="BUILDING")

    def deployment_state(self, deployment_id: str) -> str:
        self.events.append(f"state:{deployment_id}")
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def alias(self, deployment_url: str) -> AliasResult:
        self.events.append("alias")
        failed = self.alias_state != "aliased"
        return AliasResult(
            alias="sf-factory-preview.vercel.app", deployment=deployment_url, state=self.alias_state,
            detail="Vercel said no" if failed else None,
        )


def _run(store, deploy_id, events, platform, *, deploy_code=0, revision="same", retire=True):
    def deploy(_cfg, **kwargs):
        events.append("backend")
        kwargs["log_cb"]("Using token ghp_super_secret_token for the pull")
        return deploy_code

    def revision_fn():
        events.append("revision")
        if revision == "same":
            return COMMIT
        if isinstance(revision, Exception):
            raise revision
        return revision

    def retire_fn(_cfg, _domain):
        events.append("retire")
        if not retire:
            raise RuntimeError("retire refused")

    return staging_deploy.execute_staging_deploy(
        deploy_id, store,
        config_fn=_config,
        checkout_fn=_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=deploy,
        revision_fn=revision_fn,
        preview_fn=lambda _values, _domain: platform,
        retire_fn=retire_fn,
    )


def _pv(result) -> PreviewState:
    """The saved Preview steps. The store returns nested fields as plain dicts, so they are validated here."""
    return PreviewState.model_validate(result.preview or {})


def _cp(result) -> WaitingCheckpoint:
    return WaitingCheckpoint.model_validate(result.waiting_checkpoint)


def _resume(store, deploy_id, events, platform, **kwargs):
    """An explicit Refresh of the deployment wait, then one run of the job."""
    store.update("staging", deploy_id, claimed_by=None)
    store.request_refresh("staging", deploy_id, "deployment")
    return _run(store, deploy_id, events, platform, **kwargs)


# --- Step order and Refresh gates -----------------------------------------------------------------------------


def test_the_first_run_deploys_the_backend_then_submits_one_release_and_waits(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    result = _run(store, job.deploy_id, events, FakePreview(events))

    assert events == ["backend", f"release:{COMMIT[:7]}"]
    assert result.status == "waiting"
    assert _cp(result).wait_kind == "deployment"
    assert _cp(result).deployment_ids == {"preview": "dpl_123"}
    assert _pv(result).backend_verified is True
    assert _pv(result).deployment_id == "dpl_123"
    assert "ghp_super_secret_token" not in "\n".join(result.logs)


def test_refresh_advances_one_saved_step_at_a_time_and_never_resubmits(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events, states=("BUILDING", "READY"))
    _run(store, job.deploy_id, events, platform)

    still_building = _resume(store, job.deploy_id, events, platform)
    assert still_building.status == "waiting"
    assert _pv(still_building).alias is None

    aliased = _resume(store, job.deploy_id, events, platform)
    assert aliased.status == "waiting"
    assert _pv(aliased).alias["state"] == "aliased"
    assert "retire" not in events

    ready = _resume(store, job.deploy_id, events, platform)
    assert ready.status == "ready"
    assert ready.target_url == "https://sf-factory-preview.vercel.app"
    assert _pv(ready).web_retired is True
    assert events == [
        "backend", f"release:{COMMIT[:7]}",
        "state:dpl_123", "state:dpl_123", "alias",
        "revision", "retire",
    ]
    assert events.count("backend") == 1
    assert [e for e in events if e.startswith("release")] == [f"release:{COMMIT[:7]}"]
    assert events.count("alias") == 1


def test_the_web_container_is_retired_only_after_a_verified_alias_and_refresh(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events)
    _run(store, job.deploy_id, events, platform)
    _resume(store, job.deploy_id, events, platform)  # deployment READY, alias set, then waits

    assert "retire" not in events
    assert events[-1] == "alias"
    ready = _resume(store, job.deploy_id, events, platform)
    assert ready.status == "ready"
    assert events[-2:] == ["revision", "retire"]


def test_a_refresh_that_does_not_yet_serve_the_commit_keeps_the_web_container(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events)
    _run(store, job.deploy_id, events, platform)
    _resume(store, job.deploy_id, events, platform)

    result = _resume(store, job.deploy_id, events, platform, revision="f" * 40)
    assert result.status == "waiting"
    assert "retire" not in events
    assert _cp(result).wait_kind == "deployment"
    assert "expected" in result.current_label


def test_a_refresh_error_on_the_public_origin_keeps_the_web_container(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events)
    _run(store, job.deploy_id, events, platform)
    _resume(store, job.deploy_id, events, platform)

    result = _resume(store, job.deploy_id, events, platform,
                  revision=RuntimeError("DNS for preview is not set"))
    assert result.status == "waiting"
    assert "DNS for preview is not set" in result.current_label
    assert "retire" not in events


# --- Failure stops the job and keeps the checkpoint ------------------------------------------------------------


@pytest.mark.parametrize("alias_state", ["failed", "uncertain"])
def test_an_alias_that_is_not_aliased_stops_the_job_and_keeps_the_web_container(store, alias_state):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events, alias_state=alias_state)
    _run(store, job.deploy_id, events, platform)
    result = _resume(store, job.deploy_id, events, platform)

    assert result.status == "failed"
    assert f"is {alias_state}" in result.error
    assert _pv(result).alias["state"] == alias_state
    assert _pv(result).web_retired is False
    assert "retire" not in events
    assert "revision" not in events


def test_a_vercel_build_that_ends_in_error_fails_without_an_alias(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events, states=("ERROR",))
    _run(store, job.deploy_id, events, platform)
    result = _resume(store, job.deploy_id, events, platform)

    assert result.status == "failed"
    assert "ERROR" in result.error
    assert "alias" not in events
    assert "retire" not in events


def test_a_failed_backend_deploy_stops_before_any_vercel_call(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    result = _run(store, job.deploy_id, events, FakePreview(events), deploy_code=1)

    assert result.status == "failed"
    assert result.error == "Preview backend deploy failed with exit code 1."
    assert events == ["backend"]
    assert result.preview is None or _pv(result).deployment_id is None


def test_a_refused_release_stops_the_job_without_a_deployment_id(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    platform = FakePreview(events, release_error=RuntimeError("role write refused"))
    result = _run(store, job.deploy_id, events, platform)

    assert result.status == "failed"
    assert result.error == "role write refused"
    assert _pv(result).deployment_id is None
    assert "retire" not in events


def test_missing_settings_stop_the_job_before_any_host_change(store):
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    values = {**_config(), "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": ""}
    result = staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=lambda: values,
        checkout_fn=_checkout,
        deploy_fn=lambda *_a, **_k: events.append("backend") or 0,
        preview_fn=lambda _v, _d: FakePreview(events),
    )
    assert result.status == "failed"
    assert result.error == "Missing required deployment settings: FACTORY_DASHBOARD_VERCEL_PROJECT_ID"
    assert events == []


# --- Identity: a Preview stack refuses to start without its own role and data directory ---------------------


@pytest.mark.parametrize("environ, message", [
    ({"FACTORY_DATA_DIR": "/opt/factory-preview/.data"}, "FACTORY_INSTANCE_ROLE is not set"),
    ({"FACTORY_INSTANCE_ROLE": "staging"}, "FACTORY_DATA_DIR is not set"),
    ({"FACTORY_INSTANCE_ROLE": "live", "FACTORY_DATA_DIR": "/opt/factory-preview/.data"}, "must be 'staging'"),
    ({"FACTORY_INSTANCE_ROLE": "staging", "FACTORY_DATA_DIR": "/opt/sandbox-dashboard/.data"}, "must be /opt/factory-preview/.data"),
])
def test_a_preview_stack_without_its_own_role_and_data_directory_refuses_to_deploy(environ, message):
    with pytest.raises(RuntimeError, match=message):
        require_preview_identity(environ)


def test_the_declared_preview_identity_is_accepted():
    require_preview_identity({"FACTORY_INSTANCE_ROLE": "staging", "FACTORY_DATA_DIR": "/opt/factory-preview/.data"})


def test_the_preview_backend_plans_its_images_from_the_pinned_checkout(store, monkeypatch):
    """The backend's images come from the checkout it deploys, as input-addressed references (ADR 0215, #776)."""
    plan = {"components": {}, "commit": COMMIT}
    planned: list[tuple] = []
    resolved: list[tuple] = []

    def fake_plan(stack, commit, checkout_root, *, env=None):
        planned.append((stack, commit, Path(checkout_root)))
        return plan

    def fake_prepare(artifact_plan, **kwargs):
        resolved.append((artifact_plan, kwargs["stack"]))
        return {"image_vars": {"FACTORY_BACKEND_IMAGE": "ghcr.io/acme/software-factory-factory-backend:input-x"}}

    monkeypatch.setattr(staging_deploy, "checkout_stack_plan", fake_plan)
    monkeypatch.setattr(staging_deploy, "prepare_deployment_artifacts", fake_prepare)
    images: dict[str, str] = {}

    def deploy(_cfg, **kwargs):
        images.update(kwargs["ensure_images_fn"]("dashboard", COMMIT, gh_token="ghp_tok", env={}, log=print))
        return 0

    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=_config, checkout_fn=_checkout,
        ssh_check_fn=lambda _cfg: True, docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=deploy, revision_fn=lambda _domain: COMMIT,
        preview_fn=lambda _values, _domain: FakePreview(events), retire_fn=lambda _cfg, _domain: None,
    )

    assert [(stack, commit) for stack, commit, _root in planned] == [("dashboard", COMMIT)]
    assert planned[0][2].name == "release"
    assert resolved == [(plan, "dashboard")]
    assert images == {"FACTORY_BACKEND_IMAGE": "ghcr.io/acme/software-factory-factory-backend:input-x"}


def test_a_preview_job_without_its_own_pair_stops_before_the_backend_or_any_vercel_step(store):
    """The shared Factory pair is never written into the Preview backend (ADR 0212, decision 7; #765)."""
    job = store.enqueue("staging", commit=COMMIT)
    events: list[str] = []
    result = staging_deploy.execute_staging_deploy(
        job.deploy_id, store,
        config_fn=_config,
        checkout_fn=_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=lambda *_a, **_k: events.append("backend") or 0,
        revision_fn=lambda: COMMIT,
        retire_fn=lambda _cfg, _domain: events.append("retire"),
    )
    assert result.status == "failed"
    assert "STAGING_WEB_UI_USERNAME" in result.error
    assert "web-ui-password-secret" not in result.error
    assert events == []
