"""Authenticated routes: statuses, no-store caching, and that no credential crosses the wire."""

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import set_default_store
from sandbox.host_config import HostConfig
from sandbox.web import create_app
from st_support import CREDENTIAL, document

pytestmark = pytest.mark.slow_sandbox


URL = "/api/settings-transfer"


@pytest.fixture
def client(store, monkeypatch):
    set_default_store(store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client
    set_default_store(None)


def test_every_route_requires_basic_auth(client):
    client.auth = None
    assert client.get(f"{URL}/export").status_code == 401
    assert client.post(f"{URL}/preview", json={"document": document()}).status_code == 401
    assert client.post(f"{URL}/apply", json={"document": document(), "sections": ["host_settings"]}).status_code == 401


def test_export_is_a_no_store_download_without_any_credential(client, store):
    config = HostConfig(store)
    config.save("git_name", "Ada")
    config.save("test_token", CREDENTIAL)
    response = client.get(f"{URL}/export")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "attachment" in response.headers["content-disposition"]
    assert response.json()["sections"]["host_settings"] == {"git_name": "Ada"}
    assert CREDENTIAL not in response.text


def test_preview_then_apply_round_trip(client, store):
    file = document(host_settings={"git_name": "Ada", "test_token": CREDENTIAL})
    preview = client.post(f"{URL}/preview", json={"document": file})
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert preview.json()["sections"][0]["status"] == "new"
    assert CREDENTIAL not in preview.text
    applied = client.post(f"{URL}/apply", json={"document": file, "sections": ["host_settings"]})
    assert applied.status_code == 200 and applied.json()["sections"][0]["outcome"] == "applied"
    assert CREDENTIAL not in applied.text
    assert HostConfig(store).resolve("git_name") == "Ada" and HostConfig(store).resolve("test_token") is None


def test_a_newer_file_and_a_bad_selection_are_refused_with_a_message(client):
    newer = client.post(f"{URL}/preview", json={"document": {**document(), "schema_version": 9}})
    assert newer.status_code == 422 and "Update this Factory" in newer.json()["detail"]
    assert newer.headers["cache-control"] == "no-store"
    assert client.post(f"{URL}/apply", json={"document": document(), "sections": []}).status_code == 422
    assert client.post(f"{URL}/preview", json={"document": "not an export"}).status_code == 422


def test_an_oversized_file_is_refused(client):
    huge = document(host_settings={"git_name": "x" * 1_100_000})
    assert client.post(f"{URL}/preview", json={"document": huge}).status_code == 413
