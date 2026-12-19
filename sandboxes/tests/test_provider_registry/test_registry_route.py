"""GET /api/providers: the structural manifest, Basic-authenticated like the other Factory Backend routes (ADR 0149)."""

import pytest
from fastapi.testclient import TestClient

from sandbox.web import create_app

URL = "/api/providers"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client


def test_manifest_requires_basic_auth(client):
    client.auth = None
    response = client.get(URL)
    assert response.status_code == 401
    assert "Authorization" not in response.text


def test_manifest_lists_providers_in_dashboard_order_with_structural_facts_only(client):
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == [
        {"id": "codex", "title": "Codex", "sharing": "exclusive", "quota": True, "automation": True,
         "device_signin": True},
        {"id": "claude", "title": "Claude", "sharing": "exclusive", "quota": True, "automation": True,
         "device_signin": False},
        {"id": "antigravity", "title": "Antigravity", "sharing": "shared", "quota": True, "automation": True,
         "device_signin": False},
        {"id": "opencode", "title": "OpenCode", "sharing": "shared", "quota": True, "automation": True,
         "device_signin": False},
    ]
