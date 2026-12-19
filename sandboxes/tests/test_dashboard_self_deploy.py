"""Independent deployment policy exercised through its durable state interface."""

from unittest.mock import Mock

import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._configuration import encode_configuration
from sandbox.deployments._pipeline import execute

pytestmark = pytest.mark.slow_sandbox


NEW, OLD = "a" * 40, "b" * 40


@pytest.fixture(autouse=True)
def _running_coordinator_is_the_pinned_commit(monkeypatch):
    """These tests run a coordinator already at the pinned commit; a mismatch is a handoff (ADR 0215), tested separately."""
    monkeypatch.setenv("FACTORY_REVISION", NEW)


@pytest.fixture
def store(tmp_path):
    host_store = DeploymentStore(root_dir=tmp_path)
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    return host_store


def job(store):
    record = store.jobs("dashboard").create()
    return store.jobs("dashboard").update(record.deploy_id, commit=NEW, commit_short=NEW[:7])


class Runtime:
    def __init__(self, log):
        self.log = log
        self.values = {"CUSTOM_SETTING": "preserve-me"}
        self.origin = "https://backend.modal.run"
        self.events = []
        self.fail_backend = False
        self.fail_dashboard = False
        self.fail_restore = False
        self.fail_preflight = False
        self.fail_vercel = False

    def checkout(self, path, commit):
        self.events.append(("checkout", commit))
        definition = path / "sandboxes/sandbox/server.py"
        definition.parent.mkdir(parents=True)
        definition.touch()
        return path

    def require_free_space(self):
        self.events.append(("require_free_space",))

    def ensure_images(self, commit, checkout_root=None):
        self.events.append(("ensure_images", commit))
        return {}

    def reclaim_host_storage(self, commit):
        self.events.append(("reclaim", commit))

    def version(self):
        return {"commit": OLD}

    def previous_configuration(self):
        return {"CUSTOM_SETTING": "old-value"}

    def snapshot(self, values):
        return values["CUSTOM_SETTING"]

    def stop_backend(self):
        self.events.append(("stop",))

    def preflight_backend(self, root):
        self.events.append(("preflight",))
        if self.fail_preflight:
            raise RuntimeError("Maintenance protocol missing")

    def use_verified_configuration(self, secret):
        assert secret == "preserve-me"

    def deploy_backend(self, path, config):
        self.events.append(("backend", config))

    def verify_backend(self, commit):
        self.events.append(("verify", commit))
        if (commit == NEW and self.fail_backend) or (commit == OLD and self.fail_restore):
            raise RuntimeError("Verification failed")

    def deploy_dashboard(self, path, commit, *, verify_usage=True):
        self.events.append(("dashboard", commit))
        self.log("Dashboard build started")
        if self.fail_dashboard:
            raise RuntimeError("Dashboard build failed")
        return "https://apps.example.com"

    def restore_dashboard(self, path, commit, old_values):
        self.events.append(("restore_dashboard", commit))

    def verify_backend_dashboard_compatibility(self):
        self.events.append(("compatibility",))

    def verify_usage_route(self):
        self.events.append(("usage_route",))

    def verify_usage_canary(self):
        self.events.append(("usage_canary",))

    def release_vercel_dashboards(self, commit, **kwargs):
        self.events.append(("vercel", commit))
        self.log("Vercel dashboards release started")
        if self.fail_vercel:
            raise RuntimeError("Vercel dashboard release failed")
        return {"commit": commit, "complete": True}


def run(store, record, **failures):
    runtime = Runtime(lambda msg: store.jobs("dashboard").update(record.deploy_id, append_logs=[msg]))
    for name, value in failures.items():
        setattr(runtime, name, value)
    result = execute(record.deploy_id, store, runtime_factory=lambda log: runtime)
    return result, runtime


def test_backend_first_same_commit_and_durable_logs(store):
    result, runtime = run(store, job(store))
    assert result.status == "ready"
    assert result.backend_verified
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("dashboard", NEW))
    assert ("backend", "preserve-me") in runtime.events
    assert runtime.events.index(("require_free_space",)) < runtime.events.index(("ensure_images", NEW))
    assert runtime.events.index(("ensure_images", NEW)) < runtime.events.index(("verify", NEW))
    assert runtime.events.index(("ensure_images", NEW)) < runtime.events.index(("reclaim", NEW))
    assert runtime.events.index(("reclaim", NEW)) < runtime.events.index(("verify", NEW))
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("dashboard", NEW))
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("vercel", NEW))
    assert result.previous_config_secret == "old-value"
    assert result.commit == NEW
    logs = store.jobs("dashboard").get(result.deploy_id).logs
    assert "Dashboard build started" in logs
    assert "Vercel dashboards release started" in logs
    assert store.admission_status()["owner"] is None


def test_vercel_release_failure_is_retryable_without_redeploying_backend(store):
    partial, runtime = run(store, job(store), fail_vercel=True)
    assert partial.status == "partial" and partial.backend_verified
    assert "Vercel dashboard release failed" in partial.error
    assert ("vercel", NEW) in runtime.events
    retry = store.retry_dashboard(partial.deploy_id)
    result, runtime = run(store, retry)
    assert result.status == "ready"
    assert runtime.events[-1] == ("vercel", NEW)
    assert ("backend", "preserve-me") not in runtime.events


def test_failed_replacement_restores_old_revision_and_configuration(store):
    result, runtime = run(store, job(store), fail_backend=True)
    assert result.status == "failed"
    assert ("backend", "old-value") in runtime.events
    assert ("verify", OLD) in runtime.events
    assert not any(event[0] == "dashboard" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_failed_restoration_preserves_maintenance_and_blocks_new_jobs(store):
    result, _ = run(store, job(store), fail_backend=True, fail_restore=True)
    assert "operator intervention" in result.error
    assert store.admission_status()["owner"] == result.deploy_id
    with pytest.raises(RuntimeError):
        store.jobs("dashboard").create()


def test_dashboard_failure_restores_previous_stack_and_is_not_partial(store):
    failed, runtime = run(store, job(store), fail_dashboard=True)
    assert failed.status == "failed" and failed.backend_verified
    assert ("backend", "old-value") in runtime.events
    assert ("verify", OLD) in runtime.events
    assert ("restore_dashboard", OLD) in runtime.events
    assert store.admission_status()["owner"] is None
    with pytest.raises(ValueError):
        store.retry_dashboard(failed.deploy_id)


def test_active_job_does_not_expire_during_long_build(store):
    first = job(store)
    store.jobs("dashboard").update(first.deploy_id, status="backend", updated_at="2000-01-01T00:00:00+00:00")
    with pytest.raises(RuntimeError):
        store.jobs("dashboard").create()


def test_duplicate_worker_delivery_does_not_execute_twice(store):
    record = job(store)
    assert store.jobs("dashboard").claim(record.deploy_id, "first-owner")
    factory = Mock()
    execute(record.deploy_id, store, runtime_factory=factory)
    factory.assert_not_called()


def test_drain_timeout_preserves_old_backend_and_reports_blockers(store):
    class BusyRuntime(Runtime):
        def close_maintenance(self, owner):
            self.events.append(("close_maintenance", owner))
            return {}

        def maintenance_status(self):
            return {"owner": None, "active": {"busy": "Launch Request 123"}}

        def open_maintenance(self, owner):
            self.events.append(("open_maintenance", owner))

    record = job(store)
    runtime = BusyRuntime(lambda message: None)
    ticks = iter([0, 901])
    result = execute(record.deploy_id, store, runtime_factory=lambda log: runtime,
                     clock=lambda: next(ticks), sleep=lambda seconds: None)
    assert result.status == "failed" and "Launch Request 123" in result.error
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_low_host_disk_fails_before_images_are_pulled(store):
    class FullHostRuntime(Runtime):
        def require_free_space(self):
            self.events.append(("require_free_space",))
            raise RuntimeError("Factory Host has only 2.5 GiB free before image pulls.")

    record = job(store)
    runtime = FullHostRuntime(lambda message: None)
    result = execute(record.deploy_id, store, runtime_factory=lambda log: runtime)

    assert result.status == "failed" and "2.5 GiB free before image pulls" in result.error
    assert ("ensure_images", NEW) not in runtime.events
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_low_host_disk_fails_before_maintenance_starts(store):
    class FullHostRuntime(Runtime):
        def reclaim_host_storage(self, commit):
            self.events.append(("reclaim", commit))
            raise RuntimeError("Factory Host has only 2.5 GiB free after pruning unused deployment images.")

    record = job(store)
    runtime = FullHostRuntime(lambda message: None)
    result = execute(record.deploy_id, store, runtime_factory=lambda log: runtime)

    assert result.status == "failed" and "2.5 GiB free" in result.error
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_retry_rejects_failed_and_superseded_jobs(store):
    first = job(store)
    store.jobs("dashboard").update(first.deploy_id, status="failed")
    with pytest.raises(ValueError):
        store.retry_dashboard(first.deploy_id)
    store.jobs("dashboard").update(first.deploy_id, status="partial", backend_verified=True)
    second = job(store)
    store.jobs("dashboard").update(second.deploy_id, status="ready")
    with pytest.raises(ValueError):
        store.retry_dashboard(first.deploy_id)


def test_configuration_preserves_unknown_keys_and_requires_explicit_identity():
    values = {"CUSTOM_SETTING": "custom", "WEB_UI_PASSWORD": "secret", "SOFTWARE_FACTORY_COMMIT": OLD}
    encoded = encode_configuration(values)
    assert "CUSTOM_SETTING" in encoded["DEPLOYMENT_FACTORY_CONFIG"]
    assert "SOFTWARE_FACTORY_COMMIT" not in encoded["DEPLOYMENT_FACTORY_CONFIG"]
    assert encoded["FACTORY_CONFIG_ID"] == encode_configuration(dict(reversed(list(values.items()))))["FACTORY_CONFIG_ID"]
def test_incompatible_selected_source_fails_before_maintenance(store):
    result, runtime = run(store, job(store), fail_preflight=True)
    assert result.status == "failed"
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_lost_dispatch_acknowledgment_cannot_overwrite_a_running_or_finished_job(store):
    record = job(store)
    assert store.jobs("dashboard").claim(record.deploy_id, "worker")
    store.jobs("dashboard").update(record.deploy_id, status="ready", backend_verified=True)
    assert store.jobs("dashboard").fail_dispatch(record.deploy_id).status == "ready"


def test_pipeline_forwards_maintenance_lifecycle_to_host_runtime(store):
    class MaintenanceRuntime(Runtime):
        def close_maintenance(self, owner):
            self.events.append(("close_maintenance", owner))
            return {}

        def maintenance_status(self):
            return {"owner": None, "active": {}}

        def open_maintenance(self, owner):
            self.events.append(("open_maintenance", owner))

    record = job(store)
    runtime = MaintenanceRuntime(lambda msg: store.jobs("dashboard").update(record.deploy_id, append_logs=[msg]))
    result = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert result.status == "ready"
    assert runtime.events.index(("ensure_images", NEW)) < runtime.events.index(("reclaim", NEW))
    assert runtime.events.index(("reclaim", NEW)) < runtime.events.index(("close_maintenance", result.deploy_id))
    assert runtime.events.index(("close_maintenance", result.deploy_id)) < runtime.events.index(("stop",))
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("dashboard", NEW))
    assert runtime.events.index(("dashboard", NEW)) < runtime.events.index(("compatibility",))
    assert runtime.events.index(("compatibility",)) < runtime.events.index(("open_maintenance", result.deploy_id))
    assert runtime.events.index(("open_maintenance", result.deploy_id)) < runtime.events.index(("vercel", NEW))
