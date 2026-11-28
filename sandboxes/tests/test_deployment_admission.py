"""Maintenance is enforced across HTTP, streamed work and queued worker admission."""

from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.deployments import _admission
from sandbox.deployments._state import DeploymentState, dispatch


@pytest.fixture
def tracked(tmp_path, monkeypatch):
    state = DeploymentState(root_dir=tmp_path)
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setattr(_admission, "_send_override", lambda op, *args, **kwargs: dispatch(state, op, args, kwargs))
    return state


def test_http_admission_lasts_for_handler_and_child_dispatch(tracked):
    worker = Mock()
    app = FastAPI()
    app.add_middleware(_admission.MaintenanceMiddleware)

    @app.post("/work")
    def work():
        tracked.close_admission("release")
        _admission.spawn(worker, "Queued worker", "request-id")
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/version")
    def version():
        return {"commit": "known"}

    client = TestClient(app)
    assert client.post("/work").json()["active"] == 2
    token = worker.spawn.call_args.kwargs["activity_token"]
    assert tracked.admission_status()["active"] == {token: "Queued worker"}
    with _admission.activity("worker", token=token):
        with _admission.activity("state operation"):
            assert len(tracked.admission_status()["active"]) == 2
    assert tracked.admission_status()["active"] == {}
    response = client.post("/work")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "30"
    assert client.get("/api/version").status_code == 200


def test_failed_dispatch_releases_reserved_activity(tracked):
    worker = Mock()
    worker.spawn.side_effect = RuntimeError("worker unavailable")
    with _admission.activity("request"):
        with pytest.raises(RuntimeError):
            _admission.spawn(worker, "queued", "request-id")
        assert len(tracked.admission_status()["active"]) == 1
    assert tracked.admission_status()["active"] == {}


def test_admission_failure_is_closed_not_an_untracked_http_request(monkeypatch):
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setattr(_admission, "reserve", Mock(side_effect=RuntimeError("transport unavailable")))
    app = FastAPI()
    app.add_middleware(_admission.MaintenanceMiddleware)
    called = Mock()

    @app.get("/work")
    def work():
        called()
        return {}

    assert TestClient(app).get("/work").status_code == 503
    called.assert_not_called()


def test_service_upgrade_requires_idle_jobs_and_keeps_gate_closed_across_restart(tracked):
    record = tracked.create_dashboard_deploy()
    with pytest.raises(RuntimeError):
        tracked.begin_upgrade()
    tracked.update_dashboard_deploy(record.deploy_id, status="failed")
    tracked.begin_upgrade()
    restarted = DeploymentState(root_dir=tracked.root_dir)
    with pytest.raises(RuntimeError):
        restarted.admit("new", "HTTP")
    with pytest.raises(Exception, match="upgraded"):
        restarted.create_docs_deploy()
    restarted.open_admission("deployment-backend-upgrade")
    restarted.admit("new", "HTTP")


def test_retried_worker_cannot_bypass_a_closed_gate_with_an_old_ticket(tracked):
    tracked.admit("worker-token", "first attempt")
    with _admission.activity("worker", token="worker-token"):
        pass
    tracked.close_admission("deployment")
    with pytest.raises(RuntimeError, match="maintenance"):
        with _admission.activity("worker retry", token="worker-token"):
            pytest.fail("A released ticket must not allow an untracked retry")
    tracked.open_admission("deployment")
    with _admission.activity("worker retry", token="worker-token"):
        assert "worker-token" in tracked.admission_status()["active"]


def test_state_lookup_refreshes_after_an_independent_service_upgrade(monkeypatch):
    monkeypatch.setattr(_admission, "_send_override", None)
    old, new = Mock(), Mock()
    lookup = Mock(side_effect=[old, new])
    monkeypatch.setattr(_admission.modal.Function, "from_name", lookup)
    _admission.send("admission_status")
    _admission.send("admission_status")
    old.remote.assert_called_once()
    new.remote.assert_called_once()


def test_read_only_routes_bypass_maintenance_tracking_while_writes_stay_gated(tracked):
    app = FastAPI()
    app.add_middleware(_admission.MaintenanceMiddleware)

    @app.get("/api/sandboxes")
    def sandboxes():
        return {"items": [], "active": len(tracked.admission_status()["active"])}

    @app.get("/api/apps")
    def apps():
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/primes")
    def primes():
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/launches/{request_id}")
    def launch_status(request_id: str):
        return {"id": request_id, "active": len(tracked.admission_status()["active"])}

    @app.get("/api/codex-admin")
    def codex_admin():
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/scratchpad/notes/{filename}")
    def scratchpad_note(filename: str):
        return {"filename": filename, "active": len(tracked.admission_status()["active"])}

    @app.post("/api/apps")
    def create_app():
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/api/sandboxes").json()["active"] == 0
    assert client.get("/api/apps").json()["active"] == 0
    assert client.get("/api/primes").json()["active"] == 0
    assert client.get("/api/launches/req-1").json()["active"] == 0
    assert client.get("/api/codex-admin").json()["active"] == 0
    # Lazy note fetch caches on miss, so it remains tracked by admission.
    assert client.get("/api/scratchpad/notes/idea.md").json()["active"] == 1

    tracked.close_admission("release")
    assert client.get("/api/sandboxes").status_code == 200
    assert client.get("/api/apps").status_code == 200
    assert client.get("/api/primes").status_code == 200
    assert client.get("/api/launches/req-1").status_code == 200
    assert client.get("/api/codex-admin").status_code == 200
    assert client.get("/api/scratchpad/notes/idea.md").status_code == 503
    assert client.post("/api/apps").status_code == 503


def test_read_only_state_operations_skip_activity_tracking(tmp_path, monkeypatch):
    from sandbox.apps import FactoryStateStore
    from sandbox.apps._state_rpc import READ_ONLY_STATE_OPERATIONS

    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    reserve_mock = Mock(return_value="tok")
    monkeypatch.setattr(_admission, "reserve", reserve_mock)

    assert {"list_apps", "list_primes", "list_apps_and_primes", "get_launch", "get_quota_state", "codex_profile_status_records"} <= READ_ONLY_STATE_OPERATIONS
    assert "delete_apps_for_sandbox" not in READ_ONLY_STATE_OPERATIONS
    assert "cache_scratchpad_body" not in READ_ONLY_STATE_OPERATIONS

    store = FactoryStateStore(root_dir=tmp_path)
    apps, primes = store.list_apps_and_primes()
    assert apps == [] and primes == []
    reserve_mock.assert_not_called()
