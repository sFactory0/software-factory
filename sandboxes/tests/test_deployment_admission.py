"""Maintenance is enforced across HTTP, streamed work and queued worker admission."""

from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.apps import FactoryStateStore
from sandbox.deployments import _admission

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def tracked(tmp_path, monkeypatch):
    factory_db = tmp_path / "factory.db"
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setattr(_admission.local_tracker, "_store", lambda: FactoryStateStore(factory_db))
    _admission.local_tracker.reset()
    yield _admission.local_tracker
    _admission.local_tracker.reset()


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


def test_maintenance_gate_stays_closed_across_store_reload(tracked):
    tracked.close_admission("deployment-backend-upgrade")
    with pytest.raises(RuntimeError):
        tracked.admit("new", "HTTP")
    tracked.reset()
    with pytest.raises(RuntimeError):
        tracked.admit("new", "HTTP")
    tracked.open_admission("deployment-backend-upgrade")
    tracked.admit("new", "HTTP")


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


def test_read_only_routes_bypass_maintenance_tracking_while_writes_stay_gated(tracked):
    app = FastAPI()
    app.add_middleware(_admission.MaintenanceMiddleware)

    @app.get("/api/sandboxes")
    def sandboxes():
        return {"items": [], "active": len(tracked.admission_status()["active"])}

    @app.get("/api/apps")
    def apps():
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/launches/{request_id}")
    def launch_status(request_id: str):
        return {"id": request_id, "active": len(tracked.admission_status()["active"])}

    @app.get("/api/sign-ins/sandbox/status")
    def sign_in_status():
        return {"active": len(tracked.admission_status()["active"])}

    @app.get("/api/config-records/{path:path}")
    def config_record(path: str):
        return {"path": path, "active": len(tracked.admission_status()["active"])}

    @app.get("/api/sandboxes/{sandbox_id}/context")
    def sandbox_context(sandbox_id: str):
        return {"sandbox_id": sandbox_id, "active": len(tracked.admission_status()["active"])}

    @app.post("/api/apps")
    def create_app():
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/api/sandboxes").json()["active"] == 0
    assert client.get("/api/apps").json()["active"] == 0
    assert client.get("/api/launches/req-1").json()["active"] == 0
    assert client.get("/api/sign-ins/sandbox/status").json()["active"] == 0
    assert client.get("/api/sandboxes/sb-1/context").json()["active"] == 0
    # A GET outside the read-only allowlist remains tracked by admission.
    assert client.get("/api/config-records/factory-host/known_hosts").json()["active"] == 1

    tracked.close_admission("release")
    assert client.get("/api/sandboxes").status_code == 200
    assert client.get("/api/apps").status_code == 200
    assert client.get("/api/launches/req-1").status_code == 200
    assert client.get("/api/sign-ins/sandbox/status").status_code == 200
    assert client.get("/api/sandboxes/sb-1/context").status_code == 200
    assert client.get("/api/config-records/factory-host/known_hosts").status_code == 503
    assert client.post("/api/apps").status_code == 503


def test_provider_manifest_stays_readable_during_maintenance(tracked):
    app = FastAPI()
    app.add_middleware(_admission.MaintenanceMiddleware)

    @app.get("/api/providers")
    def providers():
        return {"active": len(tracked.admission_status()["active"])}

    client = TestClient(app)
    assert client.get("/api/providers").json()["active"] == 0

    tracked.close_admission("release")
    assert client.get("/api/providers").status_code == 200
