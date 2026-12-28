"""HTTP boundary checks for T3 Connect management routes."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore
from sandbox.t3_connect._routes import create_router
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_routes_redact_secrets_and_reject_codex_bearer(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    app = FastAPI()
    app.include_router(create_router(lambda: db))
    client = TestClient(app)

    assert client.get("/api/t3-connect").json()["status"] == "signed_out"
    assert client.post("/api/t3-connect/login").json()["attempt"]["status"] == "pending"
    denied = client.get("/api/t3-connect", headers={"Authorization": "Bearer codex-status"})
    assert denied.status_code == 403
    rejected = client.post("/api/sandboxes/sb/t3-connect", json={"enabled": True, "profile": "all"})
    assert rejected.status_code == 400


def test_management_permission_dependency_is_enforced(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    app = FastAPI()
    app.include_router(create_router(lambda: db, management_permission=lambda _request: False))
    response = TestClient(app).post("/api/t3-connect/disconnect")
    assert response.status_code == 403
    assert TestClient(app).get("/api/t3-connect").status_code == 403



def test_device_routes_enforce_auth_and_map_signed_out_error(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    app = FastAPI()
    app.include_router(create_router(lambda: db))
    client = TestClient(app)
    assert client.get("/api/t3-connect/devices").status_code == 409
    assert client.delete("/api/t3-connect/devices/host").status_code == 409
    assert client.get("/api/t3-connect/devices", headers={"Authorization": "Bearer token"}).status_code == 403


def test_device_routes_check_management_permission(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    app = FastAPI()
    app.include_router(create_router(lambda: db, management_permission=lambda _request: False))
    client = TestClient(app)
    assert client.get("/api/t3-connect/devices").status_code == 403
    assert client.delete("/api/t3-connect/devices/host").status_code == 403


def test_device_route_happy_path_and_sanitized_failures(tmp_path):
    from sandbox.t3_connect import _state
    from sandbox.t3_connect._models import ConnectState
    from sandbox.t3_connect._protocol import ErrorCategory, ProtocolError

    class Protocol:
        def __init__(self): self.failure = None
        def list_links(self, _token):
            if self.failure: raise self.failure
            return [{"environmentId": "external"}]
        def get_t3chat_link(self, _token): return {"available": False}
        def delete_link(self, _token, _environment):
            if self.failure: raise self.failure

    protocol = Protocol()
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    _state.modify(db, lambda _: ConnectState(account_user_id="user", access_token="private-token", token_expires_at=4_000_000_000))
    app = FastAPI()
    app.include_router(create_router(lambda: db, protocol_factory=lambda: protocol))
    client = TestClient(app)
    assert client.get("/api/t3-connect/devices").json()["devices"][0]["environment_id"] == "external"
    assert "private-token" not in str(client.get("/api/t3-connect/devices").json())
    assert client.delete("/api/t3-connect/devices/external").status_code == 200
    protocol.failure = ProtocolError(ErrorCategory.TRANSIENT, "list", 503)
    response = client.get("/api/t3-connect/devices")
    assert response.status_code == 502 and "private-token" not in response.text
    protocol.failure = ProtocolError(ErrorCategory.AUTH, "delete", 403)
    response = client.delete("/api/t3-connect/devices/external")
    assert response.status_code == 409 and "private-token" not in response.text
