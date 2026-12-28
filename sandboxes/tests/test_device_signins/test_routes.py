"""The real HTTP contract: Basic auth, strict request shapes, and allowlisted output."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sandbox._auth import check_authentication
from sandbox.apps import FactoryStateStore
from sandbox.device_signins import create_router
from sandbox.t3_connect import _state as connect_state

pytestmark = pytest.mark.slow_sandbox


class Transport:
    def new_identity(self): return {"private": "PRIVATE"}
    def discover(self, _token): return [{"environmentId": "env", "name": "Duplicate name"}]
    def operate(self, _token, _environment, _identity, _session, operation, payload=None):
        if operation == "inspect":
            return {"session": {"secret": "SESSION"}, "instances": [
                {"instanceId": "codex", "managed": True, "signedIn": False}]}
        return {"session": {}, "auth": {"instanceId": "codex", "flowId": "flow", "phase": "waiting",
                                         "authorizationUrl": "https://auth.example/login"}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private")
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    connect_state.modify(store, lambda state: state.model_copy(update={
        "account_user_id": "account", "access_token": "ACCESS", "refresh_token": "REFRESH",
        "token_expires_at": 4_000_000_000,
    }))
    app = FastAPI()
    app.include_router(create_router(lambda: store, client_factory=Transport,
                                     protocol_factory=lambda: object()),
                       dependencies=[Depends(check_authentication)])
    with TestClient(app) as test_client:
        yield test_client


def test_routes_require_dashboard_basic_auth_and_reject_sandbox_bearer(client):
    assert client.get("/api/device-sign-ins").status_code == 401
    assert client.get("/api/device-sign-ins", headers={"Authorization": "Bearer sandbox"}).status_code == 401
    client.auth = ("operator", "private")
    response = client.get("/api/device-sign-ins")
    assert response.status_code == 200
    assert response.json()["devices"] == []


def test_routes_validate_unknown_fields_and_callback_scheme(client):
    client.auth = ("operator", "private")
    assert client.post("/api/device-sign-ins", json={"environment_id": "env", "url": "https://evil"}).status_code == 422
    device = client.post("/api/device-sign-ins", json={"environment_id": "env"})
    assert device.status_code == 201
    assert device.json()["environment_id"] == "env"
    attempt = client.post(f"/api/device-sign-ins/{device.json()['id']}/login",
                          json={"instance_id": "codex"})
    assert attempt.status_code == 200
    rejected = client.post(f"/api/device-sign-ins/{device.json()['id']}/complete",
                           json={"attempt_id": attempt.json()["attempt"]["id"], "callback_url": "http://not-tls"})
    assert rejected.status_code == 400


def test_complete_accepts_only_loopback_native_auth_callback(client):
    client.auth = ("operator", "private")
    device = client.post("/api/device-sign-ins", json={"environment_id": "env"}).json()
    attempt = client.post(f"/api/device-sign-ins/{device['id']}/login", json={"instance_id": "codex"}).json()["attempt"]
    base = f"/api/device-sign-ins/{device['id']}/complete"
    body = {"attempt_id": attempt["id"], "callback_url": "http://127.0.0.1:43821/auth/callback?code=abc&state=xyz"}
    assert client.post(base, json=body).status_code == 200
    for url in ("https://127.0.0.1/auth/callback?code=x&state=y",
                "http://localhost/auth/callback?code=x&state=y#fragment",
                "http://user@127.0.0.1/auth/callback?code=x&state=y",
                "http://example.com/auth/callback?code=x&state=y",
                "http://127.0.0.1/auth/callback?state=y",
                "http://127.0.0.1:43821/prefix/auth/callback?code=x&state=y",
                "http://127.0.0.1:43821/auth/callback?code=x&code=z&state=y",
                "http://127.0.0.1:0/auth/callback?code=x&state=y"):
        invalid = client.post(base, json={"attempt_id": attempt["id"], "callback_url": url})
        assert invalid.status_code == 400


def test_get_devices_public_response_never_serializes_private_transport_state(client):
    client.auth = ("operator", "private")
    client.post("/api/device-sign-ins", json={"environment_id": "env"})
    response = client.get("/api/device-sign-ins")
    assert response.status_code == 200
    assert "PRIVATE" not in response.text and "SESSION" not in response.text
    assert "identity" not in response.text and "session" not in response.text


def test_refresh_rejects_unknown_fields(client):
    client.auth = ("operator", "private")
    assert client.post("/api/device-sign-ins/env/refresh", json={"url": "https://foreign"}).status_code == 422
