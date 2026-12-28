from __future__ import annotations

import hashlib

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from sandbox._auth import check_authentication
from sandbox.trusted_devices import _routes, _service, _state

from .conftest import FakeClient

pytestmark = pytest.mark.slow_sandbox

BASIC = ("operator", "fixture-password")


@pytest.fixture
def app(monkeypatch, store):
    monkeypatch.setenv("WEB_UI_USERNAME", BASIC[0])
    monkeypatch.setenv("WEB_UI_PASSWORD", BASIC[1])
    monkeypatch.setattr(_routes, "_store", lambda: store)
    app = FastAPI()
    app.include_router(_routes.management_router, dependencies=[Depends(check_authentication)])
    app.include_router(_routes.device_router)
    return app


@pytest.fixture
def probe_device(store, client, factory, monkeypatch):
    monkeypatch.setattr(_service, "_client", lambda: client)
    return _service.probe(store, "https://studio.example.com/pair#token=once", client=client)["device"]["id"]


def test_management_routes_require_basic_auth(app, factory):
    with TestClient(app) as http:
        assert http.get("/api/trusted-devices").status_code == 401
        response = http.get("/api/trusted-devices", auth=BASIC)
        assert response.status_code == 200
        assert response.json()["devices"] == []
        assert response.json()["available"]["public_origin"] == "https://factory.example.com"


def test_tailscale_routes_are_authenticated_and_return_no_secret(app):
    with TestClient(app) as http:
        assert http.get("/api/trusted-devices/tailscale").status_code == 401
        response = http.get("/api/trusted-devices/tailscale", auth=BASIC)
        assert response.status_code == 200
        assert response.json()["host"]["connected"] is False
        assert "auth_url" in response.json()["host"]
        assert "tskey-" not in response.text
        refused = http.post("/api/trusted-devices/tailscale/scan", auth=BASIC)
        assert refused.status_code == 409
        assert "Join the Factory Host" in refused.text
        login = http.post(
            "/api/trusted-devices/tailscale/host/login",
            json={"hostname": "factory", "tag": "tag:factory-host"},
            auth=BASIC,
        )
        assert login.status_code == 409
        assert "Factory Host connection" in login.text


def test_tailscale_connect_and_device_t3_link_routes(app, monkeypatch):
    calls: list[tuple] = []

    def connect(store, device_id: str, user: str):
        calls.append(("connect", device_id, user))
        return {"device": {"id": "pending"}, "available": {"factory_host": True}}

    def t3_link(store, device_id: str):
        calls.append(("link", device_id))
        return {"url": "https://studio.example.com/pair#token=LINK", "status": "active"}

    monkeypatch.setattr(_routes._client_links, "connect", connect)
    monkeypatch.setattr(_routes._client_links, "t3_link", t3_link)
    with TestClient(app) as http:
        assert http.post(
            "/api/trusted-devices/tailscale/connect",
            json={"device_id": "n123", "user": "owner"},
        ).status_code == 401
        response = http.post(
            "/api/trusted-devices/tailscale/connect",
            json={"device_id": "n123", "user": "owner"},
            auth=BASIC,
        )
        assert response.status_code == 200, response.text
        assert response.json()["device"]["id"] == "pending"
        assert response.headers["cache-control"] == "no-store"

        response = http.post(f"/api/trusted-devices/{'a' * 32}/t3-links", auth=BASIC)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "active"
        assert response.headers["cache-control"] == "no-store"
    assert calls == [("connect", "n123", "owner"), ("link", "a" * 32)]


def test_probe_route_returns_a_pending_device(app, client, factory, monkeypatch):
    monkeypatch.setattr(_service, "_client", lambda: client)
    with TestClient(app) as http:
        response = http.post(
            "/api/trusted-devices/probe",
            json={"pairing_url": "https://studio.example.com/pair#token=once"},
            auth=BASIC,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["device"]["status"] == "pending"
        assert "session-secret" not in response.text


def test_installer_route_requires_the_bound_token(app, store, probe_device):
    token = "install-token"
    row = next(item for item in _state.read(store).devices if item.id == probe_device)
    row.install_token_hash = hashlib.sha256(token.encode()).hexdigest()
    row.install_token_expires_at = 10**12
    _state.modify(store, lambda state: _replace(state, row))

    with TestClient(app) as http:
        assert http.get(f"/api/device-access/installer.sh?device={probe_device}").status_code == 401
        assert http.get(
            f"/api/device-access/installer.sh?device={probe_device}",
            headers={"Authorization": "Bearer wrong"},
        ).status_code == 401
        response = http.get(
            f"/api/device-access/installer.sh?device={probe_device}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        assert "software-factory-device" in response.text
        assert response.headers["cache-control"] == "no-store"

        client_token = "device-client-token"
        row.client_token_hash = hashlib.sha256(client_token.encode()).hexdigest()
        row.access_state = "installed"
        _state.modify(store, lambda state: _replace(state, row))
        refreshed = http.get(
            f"/api/device-access/installer.sh?device={probe_device}",
            headers={"Authorization": f"Bearer {client_token}"},
        )
        assert refreshed.status_code == 200
        assert "software-factory-device" in refreshed.text

        row.access_state = "removing"
        _state.modify(store, lambda state: _replace(state, row))
        assert http.get(
            f"/api/device-access/installer.sh?device={probe_device}",
            headers={"Authorization": f"Bearer {client_token}"},
        ).status_code == 401


def test_install_and_bundle_routes_parse_form_fields_and_return_ciphertext(app, monkeypatch):
    captured: dict[str, tuple] = {}

    def fake_install(store, device_id, token, certificate, ssh_public_key):
        captured["install"] = (device_id, token, certificate, ssh_public_key)
        return "-----BEGIN PKCS7-----\nciphertext\n-----END PKCS7-----\n"

    def fake_bundle(store, device_id, token):
        captured["bundle"] = (device_id, token)
        return "-----BEGIN PKCS7-----\nrefreshed\n-----END PKCS7-----\n"

    monkeypatch.setattr(_routes._service, "device_install", fake_install)
    monkeypatch.setattr(_routes._service, "device_bundle", fake_bundle)

    with TestClient(app) as http:
        response = http.post(
            "/api/device-access/install",
            headers={"Authorization": "Bearer install-token"},
            data={
                "device_id": "a" * 32,
                "certificate": "-----BEGIN CERTIFICATE-----\ncert\n-----END CERTIFICATE-----",
                "ssh_public_key": "ssh-ed25519 AAAA comment",
            },
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("application/x-pem-file")
        assert captured["install"] == (
            "a" * 32,
            "install-token",
            "-----BEGIN CERTIFICATE-----\ncert\n-----END CERTIFICATE-----",
            "ssh-ed25519 AAAA comment",
        )
        response = http.post(
            "/api/device-access/bundle",
            headers={"Authorization": "Bearer device-token"},
            data={"device_id": "b" * 32},
        )
        assert response.status_code == 200
        assert captured["bundle"] == ("b" * 32, "device-token")
        assert http.post("/api/device-access/bundle", data={}).status_code == 401


def test_device_routes_reject_basic_auth_and_management_rejects_bearer_only(app, store):
    with TestClient(app) as http:
        response = http.post(
            "/api/device-access/bundle",
            auth=BASIC,
            data={"device_id": "b" * 32},
        )
        assert response.status_code == 401
        assert http.get(
            "/api/trusted-devices",
            headers={"Authorization": "Bearer device-token"},
        ).status_code == 401


def test_device_route_rejects_oversized_bodies(app):
    with TestClient(app) as http:
        response = http.post(
            "/api/device-access/bundle",
            headers={"Authorization": "Bearer token", "Content-Type": "application/x-www-form-urlencoded"},
            content=b"x" * 70000,
        )
        assert response.status_code == 413


def _replace(state, row):
    state.devices = [row if item.id == row.id else item for item in state.devices]
    return state


def test_device_token_route_requires_bound_client_token_and_returns_no_store_json(app, monkeypatch):
    from sandbox.trusted_devices import _token

    captured = {}

    def fake_device_token(store, device_id, token):
        captured["call"] = (device_id, token)
        return {"token": "ghs_device_runtime", "expires_at": "2099-01-01T00:00:00Z"}

    monkeypatch.setattr(_token, "device_token", fake_device_token)
    with TestClient(app) as http:
        assert http.post("/api/device-access/device-token", data={"device_id": "a" * 32}).status_code == 401
        response = http.post(
            "/api/device-access/device-token",
            headers={"Authorization": "Bearer device-client-token"},
            data={"device_id": "a" * 32},
        )
        assert response.status_code == 200, response.text
        assert response.json()["token"] == "ghs_device_runtime"
        assert response.headers["cache-control"] == "no-store"
        assert captured["call"] == ("a" * 32, "device-client-token")
