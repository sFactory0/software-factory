"""Core Deployment Stack supersede: a host-verified waiting run is refused, a build-waiting run still supersedes."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.deployment_stack._models import DeploymentStackConflict, DeploymentStackRun, DeploymentStackUnavailable
from sandbox.deployment_stack._routes import create_router
from sandbox.deployment_stack._service import DeploymentStackService
from sandbox.deployments._progress import WaitingCheckpoint, WaitingForProvider
from test_deployment_stack import COMMIT, OLD, _service, _store


def _verified_wait(*, host_verified: bool = True) -> WaitingCheckpoint:
    """The Vercel wait a run holds once its Factory Host stack has been verified."""
    return WaitingCheckpoint.create(
        wait_kind="deployment", kind="deployer", stack="core-deployment", commit=COMMIT,
        deployment_ids={"deployer": "dpl-1"}, deployment_states={"deployer": "BUILDING"},
        provider_state="BUILDING", host_verified=host_verified,
    )


def _waiting_on_vercel(tmp_path):
    """A real run whose host stack verified and whose Vercel release is still building."""
    releases = []

    def release(commit, log, input_fingerprints=None):
        releases.append(commit)
        return {"status": "waiting", "checkpoint": _verified_wait()}

    service, host, _ = _service(tmp_path, release=release)
    started = service.start()
    return service, host, started, releases


def _client(service):
    app = FastAPI()
    app.include_router(create_router(service_factory=lambda: service))
    return TestClient(app)


def test_supersede_refuses_a_host_verified_waiting_run_without_touching_state_or_host(tmp_path):
    service, host, started, releases = _waiting_on_vercel(tmp_path)
    waiting = service.status().latest_run
    assert waiting.status == "waiting"
    assert waiting.host_verified is True
    saved = service.store.load()

    response = _client(service).post("/api/deployment-stack/deploy", json={"supersede": True})

    assert response.status_code == 409
    assert "Refresh deployment status" in response.json()["detail"]
    with pytest.raises(DeploymentStackConflict, match="Refresh deployment status"):
        service.start(supersede=True)
    assert service.store.load() == saved
    assert host.started == [(started.run_id, COMMIT)]
    assert releases == [COMMIT]


@pytest.mark.parametrize(("run_verified", "checkpoint_verified"), [(True, False), (False, True)])
def test_host_verification_recorded_on_either_record_refuses_supersede(tmp_path, run_verified, checkpoint_verified):
    service, host, _ = _service(tmp_path)
    run = DeploymentStackRun(
        run_id="stack-saved", status="waiting", commit=COMMIT, commit_short=COMMIT[:7],
        current_label="Waiting for Vercel", started_at="now", updated_at="now",
        host_verified=run_verified, waiting_checkpoint=_verified_wait(host_verified=checkpoint_verified),
    )
    service.store.save({"latest_run": run.model_dump(), "target_commit": COMMIT})
    saved = service.store.load()

    with pytest.raises(DeploymentStackConflict, match="Refresh deployment status"):
        service.start(supersede=True)

    assert service.store.load() == saved
    assert host.started == []


class BuildWaitHost:
    """A host whose pinned images are not built yet: every start exits waiting on a build checkpoint."""

    def __init__(self):
        self.started: list[tuple[str, str]] = []

    def start(self, run_id, commit, log=None, *, checkpoint=None):
        self.started.append((run_id, commit))
        build = WaitingCheckpoint.create(
            wait_kind="build", kind="deployer", stack="core-deployment", commit=commit,
            plan={}, workflow_file="images.yml", artifact_components=["deployment-backend-worker"],
        )
        raise WaitingForProvider(build, "Image build dispatched.")


def test_supersede_still_replaces_a_build_waiting_run(tmp_path):
    host = BuildWaitHost()
    service = DeploymentStackService(
        _store(tmp_path), host_factory=lambda _log: host, probe=lambda: {},
        resolve_main=lambda: COMMIT, available=lambda: True, configured=lambda: True,
        start_thread=lambda fn: fn(), poll_interval=0,
    )
    first = service.start()
    waiting = service.status().latest_run
    assert waiting.status == "waiting"
    assert waiting.host_verified is False
    assert waiting.waiting_checkpoint.host_verified is False

    second = service.start(OLD, supersede=True)

    latest = service.status().latest_run
    assert second.run_id != first.run_id
    assert latest.run_id == second.run_id
    assert latest.commit == OLD
    assert latest.waiting_checkpoint.wait_kind == "build"
    assert host.started == [(first.run_id, COMMIT), (second.run_id, OLD)]


def test_existing_start_guards_still_hold_for_a_host_verified_wait(tmp_path):
    service, host, started, releases = _waiting_on_vercel(tmp_path)
    saved = service.store.load()

    with pytest.raises(DeploymentStackConflict, match="waiting"):
        service.start()
    assert service.store.load() == saved
    assert host.started == [(started.run_id, COMMIT)]

    unavailable, _, _ = _service(tmp_path, available=False)
    with pytest.raises(DeploymentStackUnavailable, match="Factory Host"):
        unavailable.start(supersede=True)
    assert releases == [COMMIT]


def test_supersede_cannot_replace_a_running_run(tmp_path):
    service, host, _ = _service(tmp_path, start_thread=lambda _fn: None)
    service.start()

    with pytest.raises(DeploymentStackConflict, match="already running"):
        service.start(supersede=True)
    assert host.started == []
