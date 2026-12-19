"""The new Connections over HTTP: write-only, fixed-text errors, and the tool report route."""

import json

import pytest
from fastapi.testclient import TestClient

from connection_support import ADMIN_TOKEN, AGE_KEY, EVERY_SECRET, TUNNEL_TOKEN
from sandbox.apps._store import set_default_store
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


URL = "/api/host-config"


@pytest.fixture
def client(config, monkeypatch, tmp_path):
    set_default_store(config.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client
    set_default_store(None)


def test_saving_each_connection_returns_only_a_hint_and_listing_never_shows_a_value(client):
    for name, value in (("tunnel_token", TUNNEL_TOKEN), ("age_private_key", AGE_KEY), ("staging_age_private_key", AGE_KEY), ("resource_plane_admin_token", ADMIN_TOKEN)):
        saved = client.put(f"{URL}/{name}", json={"value": value})
        assert saved.status_code == 200 and saved.json()["item"]["hint"] == f"…{value[-4:]}"
        assert saved.headers["cache-control"] == "no-store" and value not in saved.text
    listing = client.get(URL)
    assert all(secret not in listing.text for secret in EVERY_SECRET)
    credentials = {item["key"]: item for item in listing.json()["credentials"]}
    assert all(credentials[name]["configured"] for name in ("tunnel_token", "age_private_key", "staging_age_private_key", "resource_plane_admin_token"))


def test_saving_an_age_key_returns_its_public_key_but_never_the_private_value(client):
    saved = client.put(f"{URL}/staging_age_private_key", json={"value": AGE_KEY})
    item = saved.json()["item"]
    assert item["public_key"].startswith("age1")
    assert AGE_KEY not in saved.text
    listing = client.get(URL)
    credentials = {entry["key"]: entry for entry in listing.json()["credentials"]}
    assert credentials["staging_age_private_key"]["public_key"] == item["public_key"]
    assert AGE_KEY not in listing.text


def test_a_refused_value_is_a_fixed_text_422_that_never_echoes_the_request(client):
    bad = "AGE-SECRET-KEY-1definitely-not-valid-" + "z" * 30
    response = client.put(f"{URL}/age_private_key", json={"value": bad})
    assert response.status_code == 422 and bad not in response.text and "definitely-not-valid" not in response.text
    wrong_type = client.put(f"{URL}/tunnel_token", json={"value": {"token": TUNNEL_TOKEN}})
    assert wrong_type.status_code == 422 and TUNNEL_TOKEN not in wrong_type.text


def test_removing_a_connection_reports_it_and_leaks_nothing(client):
    client.put(f"{URL}/resource_plane_admin_token", json={"value": ADMIN_TOKEN})
    removed = client.delete(f"{URL}/resource_plane_admin_token")
    assert removed.json()["removed"] is True and removed.json()["item"]["configured"] is False and ADMIN_TOKEN not in removed.text


def test_the_tools_route_needs_auth_and_reports_the_local_factorys_saved_report(client, monkeypatch, tmp_path):
    report = {"generated_at": "2026-12-01T10:00:00Z", "tools": [{"name": "sops", "tier": "provisioned", "status": "warn", "detail": "download failed: offline"}]}
    (tmp_path / "tools.json").write_text(json.dumps(report))
    assert client.get(f"{URL}/tools").json() == {"available": False, "generated_at": None, "tools": []}  # a Factory Host
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path))
    response = client.get(f"{URL}/tools")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["available"] is True and response.json()["tools"][0]["name"] == "sops"
    client.auth = None
    assert client.get(f"{URL}/tools").status_code == 401
