"""Core Factory Stack rollouts refuse before any Factory Host change when the record and running build disagree."""

from __future__ import annotations

import httpx
import pytest

from sandbox.dashboard_self_deploy import WaitingCheckpoint
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._drift import recorded_deployment
from sandbox.deployments._pipeline import execute

EARLIER = "1" * 40  # Factory Backend commit that the newest earlier ready Core Factory Stack job left running
OTHER = "2" * 40  # a revision the running Factory Backend reports instead
TARGET = "a" * 40  # pinned commit of the rollout under test


class FakeRuntime:
    """Records every Factory Host change so a refusal can be proven to have changed nothing."""

    def __init__(self, *, running, error=None):
        self.values = {}
        self.origin = "https://factory.test"
        self.domain = "factory.test"
        self.running = running
        self.error = error
        self.checked_out = {}
        self.events = []
        self.preflights = []

    def checkout(self, path, commit):
        (path / "sandboxes" / "sandbox").mkdir(parents=True)
        (path / "sandboxes" / "sandbox" / "server.py").write_text("", encoding="utf-8")
        self.checked_out[path.name] = commit
        return path

    def previous_configuration(self):
        return {}

    def version(self):
        if self.error is not None:
            raise self.error
        return {"commit": self.running}

    def snapshot(self, values):
        return "snapshot-id"

    def preflight_backend(self, root, rollback_baseline=False, pinned_commit_accepted=False):
        self.events.append("preflight")
        self.preflights.append((root.name, rollback_baseline))

    def stop_backend(self):
        self.events.append("stop")

    def deploy_backend(self, source, config_secret):
        self.events.append("deploy")
        self.running = self.checked_out["release"]

    def verify_backend(self, commit):
        self.events.append("verify")
        if self.running != commit:
            raise RuntimeError(f"Factory Backend did not report expected revision {commit}.")

    def release_vercel_dashboards(self, commit, **kwargs):
        self.events.append("vercel")
        return {}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    host_store = DeploymentStore(root_dir=tmp_path / "state")
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    host_store.activate_config("factory-config-" + "c" * 40)
    return host_store


def _record_earlier(store, commit, *, action="updated", previous=None):
    """An earlier Core Factory Stack job that finished ready, with its Factory Backend outcome."""
    job = store.jobs("dashboard").create()
    return store.jobs("dashboard").update(
        job.deploy_id, status="ready", commit=commit, commit_short=commit[:7], previous_commit=previous,
        component_outcomes=[{"component": "factory-backend", "action": action, "status": "passed"}],
    )


def _submit(store):
    job = store.jobs("dashboard").create()
    return store.jobs("dashboard").update(job.deploy_id, commit=TARGET, commit_short=TARGET[:7])


def _run(store, job, runtime):
    return execute(job.deploy_id, store, runtime_factory=lambda log: runtime, sleep=lambda _seconds: None)


def test_matching_revisions_proceed_unchanged(store):
    _record_earlier(store, EARLIER)
    job = _submit(store)
    runtime = FakeRuntime(running=EARLIER)

    result = _run(store, job, runtime)

    assert result.status == "ready"
    assert runtime.events == ["preflight", "preflight", "stop", "deploy", "verify", "vercel"]
    assert result.previous_commit == EARLIER


def test_previous_release_is_preflighted_as_the_rollback_baseline(store):
    _record_earlier(store, EARLIER)
    job = _submit(store)
    runtime = FakeRuntime(running=EARLIER)

    _run(store, job, runtime)

    assert runtime.preflights == [("release", False), ("previous", True)]


def test_unchanged_earlier_backend_is_read_from_its_previous_commit(store):
    _record_earlier(store, "3" * 40, action="unchanged", previous=EARLIER)
    job = _submit(store)
    runtime = FakeRuntime(running=EARLIER)

    result = _run(store, job, runtime)

    assert result.status == "ready"


def test_mismatch_refuses_before_any_host_change(store):
    earlier = _record_earlier(store, EARLIER)
    job = _submit(store)
    before = store.get("dashboard", job.deploy_id)
    runtime = FakeRuntime(running=OTHER)

    result = _run(store, job, runtime)

    assert result.status == "failed"
    assert runtime.events == []
    assert EARLIER in result.error and OTHER in result.error
    assert earlier.deploy_id in result.error
    after = store.get("dashboard", job.deploy_id)
    assert after.previous_commit == before.previous_commit
    assert after.config_secret == before.config_secret


def test_unreadable_running_revision_refuses_before_any_host_change(store):
    _record_earlier(store, EARLIER)
    job = _submit(store)
    runtime = FakeRuntime(running=EARLIER, error=httpx.ConnectError("connection refused"))

    result = _run(store, job, runtime)

    assert result.status == "failed"
    assert runtime.events == []
    assert "could not be read" in result.error and "/api/version" in result.error


def test_recorded_deployment_without_a_backend_commit_refuses(store):
    earlier = _record_earlier(store, EARLIER, action="unchanged", previous=None)
    job = _submit(store)
    runtime = FakeRuntime(running=EARLIER)

    result = _run(store, job, runtime)

    assert result.status == "failed"
    assert runtime.events == []
    assert earlier.deploy_id in result.error


def test_first_rollout_has_no_recorded_revision_to_compare(store):
    job = _submit(store)
    runtime = FakeRuntime(running=OTHER)

    result = _run(store, job, runtime)

    assert result.status == "ready"


def _record(store, commit, *, status, backend_verified=True, outcomes=None, **fields):
    """A finished Core Factory Stack job with the given status, backend evidence and extra record fields."""
    job = store.jobs("dashboard").create()
    if outcomes is None:
        outcomes = [{"component": "factory-backend", "action": "updated", "status": "passed"}]
    return store.jobs("dashboard").update(
        job.deploy_id, status=status, commit=commit, commit_short=commit[:7],
        backend_verified=backend_verified, component_outcomes=outcomes, **fields,
    )


class SwapRuntime(FakeRuntime):
    """A backend deploy runs the commit of its checkout, so a restore changes which revision the drift check reads."""

    def __init__(self, *, running, fail_compatibility=False):
        super().__init__(running=running)
        self.fail_compatibility = fail_compatibility

    def deploy_backend(self, source, config_secret):
        self.events.append("deploy")
        self.running = self.checked_out[source.name]

    def verify_backend_dashboard_compatibility(self):
        self.events.append("compatibility")
        if self.fail_compatibility:
            raise RuntimeError("Compatibility preflight failed")


def test_failed_job_that_verified_and_kept_its_backend_is_the_running_build(store):
    _record_earlier(store, EARLIER)
    superseded = _record(store, OTHER, status="failed")
    target = _submit(store)

    assert recorded_deployment(store, target.deploy_id) == (superseded.deploy_id, OTHER)
    assert _run(store, target, FakeRuntime(running=OTHER)).status == "ready"


def test_failed_job_that_never_verified_its_backend_is_read_through(store):
    earlier = _record_earlier(store, EARLIER)
    _record(store, OTHER, status="failed", backend_verified=False)
    target = _submit(store)

    assert recorded_deployment(store, target.deploy_id) == (earlier.deploy_id, EARLIER)


def test_rolled_back_candidate_is_skipped_because_the_accepted_commit_runs(store):
    accepted = _record_earlier(store, EARLIER)
    _record(store, OTHER, status="failed", recovery_outcome="rolled_back")
    target = _submit(store)

    assert recorded_deployment(store, target.deploy_id) == (accepted.deploy_id, EARLIER)


def test_superseded_rollback_candidate_is_skipped_because_its_checkpoint_names_the_accepted_commit(store):
    accepted = _record_earlier(store, EARLIER)
    checkpoint = WaitingCheckpoint.create(
        wait_kind="deployment", kind="dashboard", stack="core-factory", commit=EARLIER,
    )
    _record(store, OTHER, status="failed", waiting_checkpoint=checkpoint.model_dump())
    target = _submit(store)

    assert recorded_deployment(store, target.deploy_id) == (accepted.deploy_id, EARLIER)


def test_job_restored_after_a_failed_swap_leaves_the_previous_commit_running(store):
    _record_earlier(store, EARLIER)
    job = _submit(store)
    swapped = SwapRuntime(running=EARLIER, fail_compatibility=True)

    failed = _run(store, job, swapped)

    assert failed.status == "failed" and failed.backend_verified
    assert swapped.running == EARLIER  # the restore put the previous backend back
    target = _submit(store)
    assert recorded_deployment(store, target.deploy_id) == (failed.deploy_id, EARLIER)
    assert _run(store, target, FakeRuntime(running=EARLIER)).status == "ready"


@pytest.mark.parametrize(("previous", "live"), [(EARLIER, EARLIER), (None, OTHER)],
                         ids=["verified-live-commit", "legacy-record-names-its-commit"])
def test_dashboard_only_job_names_the_commit_it_verified_as_live(store, previous, live):
    retained = _record(
        store, OTHER, status="partial", dashboard_only=True, previous_commit=previous,
        outcomes=[{"component": "factory-backend", "action": "unchanged", "status": "passed"}],
    )
    target = _submit(store)

    assert recorded_deployment(store, target.deploy_id) == (retained.deploy_id, live)
