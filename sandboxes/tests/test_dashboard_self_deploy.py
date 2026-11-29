"""Independent deployment policy exercised through its durable state interface."""

from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.deployments._api import router
from sandbox.deployments._configuration import encode_configuration, deployment_identity
from sandbox.deployments._pipeline import execute
from sandbox.deployments._state import DeploymentState, dispatch
from sandbox.dashboard_self_deploy import DashboardDeployConflictError
from sandbox.web import check_authentication

NEW, OLD = "a" * 40, "b" * 40


@pytest.fixture
def store(tmp_path):
    return DeploymentState(root_dir=tmp_path)


def job(store):
    record = store.create_dashboard_deploy()
    return store.update_dashboard_deploy(record.deploy_id, commit=NEW, commit_short=NEW[:7])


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

    def checkout(self, path, commit):
        self.events.append(("checkout", commit))
        definition = path / "sandboxes/sandbox/server.py"
        definition.parent.mkdir(parents=True)
        definition.touch()
        return path

    def ensure_images(self, commit):
        self.events.append(("ensure_images", commit))
        return {}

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

    def deploy_dashboard(self, path, commit):
        self.events.append(("dashboard", commit))
        self.log("Dashboard build started")
        if self.fail_dashboard:
            raise RuntimeError("Dashboard build failed")
        return "https://apps.example.com"


def run(store, record, **failures):
    runtime = Runtime(lambda msg: store.update_dashboard_deploy(record.deploy_id, append_logs=[msg]))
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
    assert runtime.events.index(("ensure_images", NEW)) < runtime.events.index(("verify", NEW))
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("dashboard", NEW))
    assert result.previous_config_secret == "old-value"
    assert result.commit == NEW
    assert "Dashboard build started" in store.get_dashboard_deploy(result.deploy_id).logs
    assert store.admission_status()["owner"] is None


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
    with pytest.raises(DashboardDeployConflictError):
        store.create_dashboard_deploy()


def test_dashboard_failure_and_retry_never_redeploy_backend(store):
    partial, _ = run(store, job(store), fail_dashboard=True)
    assert partial.status == "partial" and partial.backend_verified
    retry = store.retry_dashboard(partial.deploy_id)
    assert retry.commit == NEW and retry.dashboard_only
    result, runtime = run(store, retry)
    assert result.status == "ready"
    assert ("verify", NEW) in runtime.events
    assert not any(event[0] in ("backend", "stop") for event in runtime.events)


def test_active_job_does_not_expire_during_long_build(store):
    first = job(store)
    store.update_dashboard_deploy(first.deploy_id, status="backend", updated_at="2000-01-01T00:00:00+00:00")
    with pytest.raises(DashboardDeployConflictError):
        store.create_dashboard_deploy()


def test_duplicate_worker_delivery_does_not_execute_twice(store):
    record = job(store)
    assert store.claim_deployment(record.deploy_id, "first-owner")
    factory = Mock()
    execute(record.deploy_id, store, runtime_factory=factory)
    factory.assert_not_called()


def test_drain_timeout_preserves_old_backend_and_reports_blockers(store):
    record = job(store)
    store.admit("busy", "Launch Request 123")
    runtime = Runtime(lambda message: None)
    ticks = iter([0, 901])
    result = execute(record.deploy_id, store, runtime_factory=lambda log: runtime,
                     clock=lambda: next(ticks), sleep=lambda seconds: None)
    assert result.status == "failed" and "Launch Request 123" in result.error
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None
    assert "busy" in store.admission_status()["active"]


def test_gate_tracks_children_and_state_calls_but_denies_new_requests(store):
    dispatch(store, "admit", ("http", "HTTP request"), {})
    dispatch(store, "close_admission", ("deployment",), {})
    with pytest.raises(RuntimeError):
        dispatch(store, "admit", ("new", "New HTTP request"), {})
    dispatch(store, "admit", ("worker", "Queued launch"), {"parent": "http"})
    dispatch(store, "release", ("http",), {})
    dispatch(store, "admit", ("state", "State RPC"), {"parent": "worker"})
    assert set(store.admission_status()["active"]) == {"worker", "state"}
    restarted = DeploymentState(root_dir=store.root_dir)
    assert restarted.admission_status()["owner"] == "deployment"
    with pytest.raises(RuntimeError):
        restarted.open_admission("unrelated")


def test_retry_rejects_failed_and_superseded_jobs(store):
    first = job(store)
    store.update_dashboard_deploy(first.deploy_id, status="failed")
    with pytest.raises(ValueError):
        store.retry_dashboard(first.deploy_id)
    store.update_dashboard_deploy(first.deploy_id, status="partial", backend_verified=True)
    second = job(store)
    store.update_dashboard_deploy(second.deploy_id, status="ready")
    with pytest.raises(ValueError):
        store.retry_dashboard(first.deploy_id)


def test_configuration_preserves_unknown_keys_and_requires_explicit_identity():
    values = {"CUSTOM_SETTING": "custom", "WEB_UI_PASSWORD": "secret", "SOFTWARE_FACTORY_COMMIT": OLD}
    encoded = encode_configuration(values)
    assert "CUSTOM_SETTING" in encoded["DEPLOYMENT_FACTORY_CONFIG"]
    assert "SOFTWARE_FACTORY_COMMIT" not in encoded["DEPLOYMENT_FACTORY_CONFIG"]
    assert encoded["FACTORY_CONFIG_ID"] == encode_configuration(dict(reversed(list(values.items()))))["FACTORY_CONFIG_ID"]
    with pytest.raises(ValueError):
        deployment_identity(values)
    identity = deployment_identity({"MODAL_TOKENS": '[{"name":"prod","token_id":"id","token_secret":"secret","active":true}]'})
    assert identity["MODAL_TOKEN_ID"] == "id"


def test_api_pins_main_at_enqueue_and_status_does_not_use_factory_state(store, monkeypatch):
    from sandbox.deployments import _api
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.setenv("DEPLOYMENT_BACKEND_MODE", "1")
    monkeypatch.setenv("DEPLOYMENT_FACTORY_CONFIG", '{"GH_ORG_NAME":"example","GH_TOKEN":"token"}')
    monkeypatch.setattr(_api, "store", lambda: store)
    monkeypatch.setattr(_api, "resolve_main", lambda values: NEW)
    app = FastAPI()
    app.include_router(router, dependencies=[Depends(check_authentication)])
    client = TestClient(app)
    assert client.post("/api/dashboard/deploy").status_code == 401
    with patch("sandbox.deployments._api.modal.Function.from_name") as worker:
        response = client.post("/api/dashboard/deploy", auth=("operator", "password"))
        assert response.status_code == 202
        data = response.json()
        assert data["commit"] == NEW
        worker.return_value.spawn.assert_called_once_with(data["deploy_id"])
        latest = client.get("/api/dashboard/deploy", auth=("operator", "password")).json()
        assert latest["deploy"]["commit"] == NEW


def test_incompatible_selected_source_fails_before_maintenance(store):
    result, runtime = run(store, job(store), fail_preflight=True)
    assert result.status == "failed"
    assert not any(event[0] == "stop" for event in runtime.events)
    assert store.admission_status()["owner"] is None


def test_lost_dispatch_acknowledgment_cannot_overwrite_a_running_or_finished_job(store):
    record = job(store)
    assert store.claim_deployment(record.deploy_id, "worker")
    store.update_dashboard_deploy(record.deploy_id, status="ready", backend_verified=True)
    assert store.fail_dispatch(record.deploy_id).status == "ready"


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
    runtime = MaintenanceRuntime(lambda msg: store.update_dashboard_deploy(record.deploy_id, append_logs=[msg]))
    result = execute(record.deploy_id, store, runtime_factory=lambda _log: runtime)
    assert result.status == "ready"
    assert runtime.events.index(("ensure_images", NEW)) < runtime.events.index(("close_maintenance", result.deploy_id))
    assert runtime.events.index(("close_maintenance", result.deploy_id)) < runtime.events.index(("stop",))
    assert runtime.events.index(("verify", NEW)) < runtime.events.index(("open_maintenance", result.deploy_id))
    assert runtime.events.index(("open_maintenance", result.deploy_id)) < runtime.events.index(("dashboard", NEW))
