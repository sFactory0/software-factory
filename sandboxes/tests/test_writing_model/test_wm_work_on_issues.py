"""The Work on Issues Template is retired from Factory Settings (ADR 0239 decision 5)."""

import base64
import json

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.web import app

pytestmark = pytest.mark.slow_sandbox


MODEL = "antigravity-hydrogen"


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    store.save_repo_catalog(RepositoryCatalogCache(org="owner", repos=[
        CachedGitHubRepo(full_name="owner/app", owner="owner", name="app")]))
    set_default_store(store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    token = base64.b64encode(b"operator:password").decode()
    with TestClient(app, headers={"Authorization": f"Basic {token}"}) as c:
        c.store = store
        yield c
    set_default_store(None)


def _put(client, **fields):
    return client.put("/api/settings", json={"writing_model": MODEL, "default_repository": "owner/app", **fields})


def test_settings_view_no_longer_carries_the_template(client):
    view = client.get("/api/settings").json()
    assert "work_on_issues_template" not in view
    assert "work_on_issues_default" not in view
    assert view["issue_improvement_prompt"]


def test_an_older_client_that_still_sends_the_template_is_accepted_and_nothing_is_stored(client):
    response = _put(client, work_on_issues_template="Fix:\n{{issues}}", issue_improvement_prompt="Terse")
    assert response.status_code == 200
    assert "work_on_issues_template" not in response.json()
    assert "work_on_issues_template" not in client.store.get_factory_settings().model_dump()
    assert "work_on_issues_template" not in client.store.get_agent_config()[0]["prompts"]
    assert client.get("/api/settings").json()["issue_improvement_prompt"] == "Terse"


def test_a_stored_record_that_still_carries_the_template_loads_with_the_key_ignored(client):
    raw = {"writing_model": MODEL, "default_repository": "owner/app", "default_repository_set": True,
           "work_on_issues_template": "Old {{issues}}"}
    with client.store._tx() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO singletons (name, updated_at, data_json) VALUES (?, ?, ?)",
            ("factory_settings", "2026-12-01T00:00:00+00:00", json.dumps(raw)),
        )
    saved = client.store.get_factory_settings()
    assert saved.default_repository == "owner/app" and saved.default_repository_set is True
    assert "work_on_issues_template" not in saved.model_dump()
    assert client.get("/api/settings").status_code == 200
