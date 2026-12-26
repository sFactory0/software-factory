"""Core Deployment Stack service: preflight, host progress, Vercel release, partial retry."""

from __future__ import annotations

import io
import tarfile

import pytest

from sandbox.deployment_stack import _service as stack_service
from sandbox.deployment_stack._models import (
    DeploymentStackConflict,
    DeploymentStackUnavailable,
)
from sandbox.deployment_stack._service import DeploymentStackService
from sandbox.deployment_stack._store import DeploymentStackStore
from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._source_store import SourceArchiveStore

COMMIT = "a" * 40
OLD = "b" * 40


def _store(tmp_path):
    return DeploymentStackStore(ProviderSnapshotStore(str(tmp_path / "factory.db")))


class Handle:
    def __init__(self, polls, tail=None):
        self.polls = list(polls)
        self.tail = tail or ["host log line"]

    def poll(self):
        if len(self.polls) > 1:
            return self.polls.pop(0)
        return self.polls[0]

    def log_tail(self):
        return list(self.tail)


class Host:
    def __init__(self, handle):
        self.handle = handle
        self.started: list[tuple] = []

    def start(self, run_id, commit, log=None):
        self.started.append((run_id, commit))
        return self.handle


def _service(tmp_path, *, handle=None, available=True, configured=True, release=None, resolve_main=None,
             start_thread=lambda fn: fn(), probe=None):
    host = Host(handle or Handle([{"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}]))
    calls = {"release": []}

    def default_release(commit, log, input_fingerprints=None):
        calls["release"].append(commit)
        calls.setdefault("markers", []).append(input_fingerprints)
        log("Vercel Deployer Dashboard verified.")
        return {"verified": True}

    vercel = release if release is not None else default_release
    service = DeploymentStackService(
        _store(tmp_path),
        host_factory=lambda _log: host,
        probe=probe or (lambda: {
            "running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
            "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64,
        }),
        resolve_main=resolve_main or (lambda: COMMIT),
        vercel_release=vercel,
        available=lambda: available,
        configured=lambda: configured,
        start_thread=start_thread,
        poll_interval=0,
    )
    return service, host, calls


def test_status_exposes_running_commits_and_disabled_reasons(tmp_path):
    service, _, _ = _service(tmp_path, available=False, configured=False)
    status = service.status()
    assert status.available is False
    assert status.configured is False
    assert status.running_backend_commit == OLD
    assert status.running_dashboard_fingerprint == "f" * 64
    assert any("only on a Factory Host" in reason for reason in status.blocked_reasons)


def test_start_runs_the_host_script_then_releases_and_verifies_vercel(tmp_path):
    handle = Handle([
        {"STATUS": "running", "LABEL": "Pulling images", "HOST_VERIFIED": "false"},
        {"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"},
    ])
    service, host, calls = _service(tmp_path, handle=handle)

    started = service.start()
    status = service.status()

    assert started.run_id.startswith("stack-")
    assert host.started == [(started.run_id, COMMIT)]
    assert calls["release"] == [COMMIT]
    assert status.latest_run is not None
    assert status.latest_run.status == "ready"
    assert status.latest_run.host_verified is True
    assert status.latest_run.vercel_verified is True
    assert status.target_commit == COMMIT
    assert any("Pulling images" in line or "Vercel Deployer Dashboard verified." in line
               for line in status.latest_run.logs)


def test_an_active_run_blocks_a_second_submission_until_it_finishes(tmp_path):
    handle = Handle([{"STATUS": "running", "LABEL": "Pulling", "HOST_VERIFIED": "false"}])
    service, _, _ = _service(tmp_path, handle=handle, start_thread=lambda _fn: None)
    service.start()

    with pytest.raises(DeploymentStackConflict, match="already running"):
        service.start()


def test_unavailable_and_unconfigured_reject_submissions(tmp_path):
    with pytest.raises(DeploymentStackUnavailable, match="Factory Host"):
        _service(tmp_path, available=False)[0].start()
    with pytest.raises(DeploymentStackUnavailable, match="Factory Host connection"):
        _service(tmp_path, configured=False)[0].start()


def test_invalid_commit_is_rejected_before_any_host_action(tmp_path):
    service, host, _ = _service(tmp_path)
    with pytest.raises(ValueError, match="immutable full Git commit"):
        service.start("short")
    assert host.started == []


def test_host_script_failure_records_the_error_and_skips_vercel(tmp_path):
    handle = Handle(
        [{"STATUS": "failed", "LABEL": "Host failed", "HOST_VERIFIED": "false", "ERROR": "rollback restored"}],
        tail=["Deployment Backend did not report aaaaaaa"],
    )
    service, _, calls = _service(tmp_path, handle=handle)

    service.start()
    latest = service.status().latest_run

    assert latest.status == "failed"
    assert "rollback restored" in (latest.error or "")
    assert calls["release"] == []


def test_vercel_failure_is_partial_and_explicit_retry_releases_only_vercel(tmp_path):
    outcomes = iter([
        RuntimeError("Vercel is temporarily unavailable"),
        {"verified": True},
    ])

    def release(_commit, _log, input_fingerprints=None):
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    service, host, _ = _service(tmp_path, release=release)
    started = service.start()
    partial = service.status().latest_run

    assert partial.status == "partial"
    assert partial.host_verified is True
    assert partial.vercel_verified is False
    assert "Vercel is temporarily unavailable" in (partial.error or "")

    retried = service.retry(started.run_id)
    assert retried.run_id == started.run_id
    ready = service.status().latest_run
    assert ready.status == "ready"
    assert ready.host_verified and ready.vercel_verified
    assert len(host.started) == 1


def test_retry_refuses_a_run_that_is_not_partial(tmp_path):
    service, _, _ = _service(tmp_path)
    started = service.start()
    with pytest.raises(DeploymentStackConflict, match="Only a partial"):
        service.retry(started.run_id)


def _archive(commit: str) -> bytes:
    """A plain tar that names ``commit`` in git's global pax header, as ``git archive`` writes it."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit}) as archive:
        payload = b"tracked\n"
        info = tarfile.TarInfo("tracked.txt")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def test_default_vercel_release_stages_then_submits_once_then_refresh_verifies(tmp_path, monkeypatch):
    from sandbox.deployment_stack._service import _default_vercel_release
    from sandbox.deployments._progress import WaitingCheckpoint, _now_iso

    calls = []
    logs = []
    exported = []
    staged_at_deploy = []
    sources = SourceArchiveStore(tmp_path / "staged")

    def export(commit, values):
        exported.append(commit)
        return _archive(commit)

    monkeypatch.setattr(stack_service, "_runtime_values", lambda: {})
    monkeypatch.setattr(stack_service, "source_archive", export)

    class FakeDashboards:
        def __init__(self):
            self.sources = sources

        def deploy(self, commit, kinds=None, input_fingerprints=None, clear_absent=False):
            calls.append(("deploy", commit, tuple(kinds or ()), input_fingerprints, clear_absent))
            staged_at_deploy.append(sorted(path.name for path in sources.directory.glob("*.tar")))
            return {"data": {
                "commit": commit,
                "deployments": {"deployer": {"id": "dpl-1", "state": "BUILDING", "verified": False}},
                "deployment_commits": {"deployer": commit},
            }}

        def refresh(self, kinds=None):
            calls.append(("refresh", tuple(kinds or ())))
            return {"data": {
                "commit": COMMIT,
                "deployments": {"deployer": {"id": "dpl-1", "state": "READY", "verified": True}},
                "deployment_commits": {"deployer": COMMIT},
            }}

    marker = {"deployer": "d" * 64}
    submitted = _default_vercel_release(
        lambda: FakeDashboards(), COMMIT, logs.append, input_fingerprints=marker,
    )
    assert submitted["status"] == "waiting"
    checkpoint = submitted["checkpoint"]
    assert isinstance(checkpoint, WaitingCheckpoint)
    assert checkpoint.wait_kind == "deployment"
    assert checkpoint.kind == "deployer"
    assert checkpoint.deployment_ids == {"deployer": "dpl-1"}
    # The pinned commit's archive is exported and staged before the deploy that consumes it: no manual upload (#904).
    assert exported == [COMMIT]
    assert staged_at_deploy == [[f"{COMMIT}.tar"]]
    assert calls == [("deploy", COMMIT, ("deployer",), marker, True)]

    refreshed = _default_vercel_release(
        lambda: FakeDashboards(), COMMIT, logs.append, input_fingerprints=marker,
        checkpoint=checkpoint.touched(refresh_requested_at=_now_iso()),
    )
    assert refreshed == {"verified": True}
    assert calls == [("deploy", COMMIT, ("deployer",), marker, True), ("refresh", ("deployer",))]
    assert exported == [COMMIT]
    assert any("verified" in line for line in logs)


def test_a_stack_run_stages_its_archive_and_reaches_ready_with_no_manual_upload(tmp_path, monkeypatch):
    released = []
    monkeypatch.setattr(stack_service, "_runtime_values", lambda: {})
    monkeypatch.setattr(stack_service, "source_archive", lambda commit, values: _archive(commit))
    sources = SourceArchiveStore(tmp_path / "staged")

    class Dashboards:
        def __init__(self):
            self.sources = sources

        def deploy(self, commit, kinds=None, input_fingerprints=None, clear_absent=False):
            # The release consumes the archive that the stack staged for this commit.
            released.append(sources.export(commit, tmp_path / "release"))
            return {"data": {
                "commit": commit,
                "deployments": {"deployer": {"id": "dpl-1", "state": "BUILDING", "verified": False}},
                "deployment_commits": {"deployer": commit},
            }}

        def refresh(self, kinds=None):
            return {"data": {
                "commit": COMMIT,
                "deployments": {"deployer": {"id": "dpl-1", "state": "READY", "verified": True}},
                "deployment_commits": {"deployer": COMMIT},
            }}

    host = Host(Handle([{"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}]))
    service = DeploymentStackService(
        _store(tmp_path),
        host_factory=lambda _log: host,
        probe=lambda: {"running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
                       "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64},
        resolve_main=lambda: COMMIT,
        vercel_dashboards_getter=Dashboards,
        available=lambda: True,
        configured=lambda: True,
        start_thread=lambda fn: fn(),
        poll_interval=0,
    )

    started = service.start()
    assert service.status().latest_run.status == "waiting"
    service.refresh(started.run_id, "deployment")
    latest = service.status().latest_run

    assert released == [True]
    assert latest.status == "ready"
    assert latest.host_verified is True
    assert latest.vercel_verified is True


def test_a_run_whose_archive_cannot_be_exported_never_deploys_and_stays_partial(tmp_path, monkeypatch):
    deployed = []

    def refuse(commit, values):
        raise RuntimeError("GitHub source checkout failed; verify repository access and the selected commit.")

    monkeypatch.setattr(stack_service, "_runtime_values", lambda: {})
    monkeypatch.setattr(stack_service, "source_archive", refuse)

    class Dashboards:
        def __init__(self):
            self.sources = SourceArchiveStore(tmp_path / "staged")

        def deploy(self, commit, **kwargs):
            deployed.append(commit)
            return {"data": {}}

    host = Host(Handle([{"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}]))
    service = DeploymentStackService(
        _store(tmp_path),
        host_factory=lambda _log: host,
        probe=lambda: {"running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
                       "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64},
        resolve_main=lambda: COMMIT,
        vercel_dashboards_getter=Dashboards,
        available=lambda: True,
        configured=lambda: True,
        start_thread=lambda fn: fn(),
        poll_interval=0,
    )

    service.start()
    latest = service.status().latest_run

    assert deployed == []
    assert latest.status == "partial"
    assert latest.host_verified is True
    assert latest.vercel_verified is False
    assert "GitHub source checkout failed" in (latest.error or "")


def test_waiting_build_run_refreshes_once_and_continues_host_and_vercel(tmp_path):
    from sandbox.deployments._progress import WaitingCheckpoint, WaitingForProvider

    checkpoint = WaitingCheckpoint.create(
        wait_kind="build", kind="deployer", stack="core-deployment", commit=COMMIT,
        plan={"components": {"deployment-backend-worker": {"reference": "ghcr.io/acme/software-factory-deployment-backend-worker:input-abc"}}},
        workflow_file="images.yml", workflow_dispatched_at="2026-12-20T00:00:00Z",
        artifact_components=["deployment-backend-worker"],
    )
    calls = []

    class Handle:
        def poll(self):
            return {"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}

        def log_tail(self):
            return []

    class Host:
        def __init__(self):
            self.started = []

        def start(self, run_id, commit, log=None, *, checkpoint=None):
            self.started.append((run_id, commit, checkpoint))
            if checkpoint is None:
                raise WaitingForProvider(checkpoint_value, "build requested")
            return Handle()

    checkpoint_value = checkpoint
    host = Host()
    deployment_wait = WaitingCheckpoint.create(
        wait_kind="deployment", kind="deployer", stack="core-deployment", commit=COMMIT,
        plan={"input_fingerprints": {"deployer": "d" * 64}},
        deployment_ids={"deployer": "dpl-1"}, deployment_states={"deployer": "BUILDING"},
        provider_state="BUILDING", host_verified=True,
    )
    outcomes = iter([
        {"status": "waiting", "checkpoint": deployment_wait},
        {"verified": True},
    ])

    def release(commit, log, input_fingerprints=None, **kwargs):
        calls.append((commit, kwargs.get("checkpoint")))
        return next(outcomes)

    service = DeploymentStackService(
        _store(tmp_path), host_factory=lambda _log: host,
        probe=lambda: {"running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
                       "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64},
        resolve_main=lambda: COMMIT, vercel_release=release,
        available=lambda: True, configured=lambda: True,
        start_thread=lambda fn: fn(), poll_interval=0,
    )
    started = service.start()
    waiting = service.status().latest_run
    assert waiting.status == "waiting"
    assert waiting.waiting_checkpoint is not None
    assert waiting.waiting_checkpoint.wait_kind == "build"

    with pytest.raises(DeploymentStackConflict, match="waiting"):
        service.start()
    refreshed = service.refresh(started.run_id, "build")
    assert refreshed.waiting_checkpoint is not None
    # Refresh returned to waiting for deployment after one build check, host upgrade, and Vercel submit.
    after_build = service.status().latest_run
    assert after_build.status == "waiting"
    assert after_build.waiting_checkpoint.wait_kind == "deployment"
    assert host.started[-1][2] is not None
    assert len(calls) == 1


def test_host_execution_marker_is_persisted_and_passed_to_the_deployer_release(tmp_path):
    marker = "d" * 64
    handle = Handle([{"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}])
    handle.deployer_input_fingerprint = marker
    host = Host(handle)
    calls = []

    def release(commit, log, input_fingerprints=None):
        calls.append((commit, input_fingerprints))
        return {"verified": True}

    service = DeploymentStackService(
        _store(tmp_path),
        host_factory=lambda _log: host,
        probe=lambda: {"running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
                       "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64},
        resolve_main=lambda: COMMIT,
        vercel_release=release,
        available=lambda: True,
        configured=lambda: True,
        start_thread=lambda fn: fn(),
        poll_interval=0,
    )
    started = service.start()
    latest = service.status().latest_run

    assert calls == [(COMMIT, {"deployer": marker})]
    assert latest.status == "ready"
    assert latest.deployer_input_fingerprint == marker


def test_partial_retry_reuses_the_saved_deployer_marker(tmp_path):
    marker = "d" * 64
    handle = Handle([{"STATUS": "ready", "LABEL": "Host live", "HOST_VERIFIED": "true"}])
    handle.deployer_input_fingerprint = marker
    host = Host(handle)
    outcomes = iter([RuntimeError("Vercel unavailable"), {"verified": True}])
    markers = []

    def release(commit, log, input_fingerprints=None):
        markers.append(input_fingerprints)
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    service = DeploymentStackService(
        _store(tmp_path),
        host_factory=lambda _log: host,
        probe=lambda: {"running_backend_commit": OLD, "running_backend_fingerprint": "e" * 64,
                       "running_dashboard_commit": OLD, "running_dashboard_fingerprint": "f" * 64},
        resolve_main=lambda: COMMIT,
        vercel_release=release,
        available=lambda: True,
        configured=lambda: True,
        start_thread=lambda fn: fn(),
        poll_interval=0,
    )
    started = service.start()
    assert service.status().latest_run.status == "partial"
    service.retry(started.run_id)
    latest = service.status().latest_run

    assert latest.status == "ready"
    assert markers == [{"deployer": marker}, {"deployer": marker}]
