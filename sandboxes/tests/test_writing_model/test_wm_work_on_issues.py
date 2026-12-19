"""Work on Issues Template in Factory Settings (ADR 0123): default, edits, reset and validation."""

import base64

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.web import app
from sandbox.writing_model._settings import DEFAULT_WORK_ON_ISSUES_TEMPLATE, WORK_ON_ISSUES_MAX_LENGTH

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


def test_default_template_names_the_placeholder_and_the_one_pull_request_workflow(client):
    view = client.get("/api/settings").json()
    assert view["work_on_issues_template"] == view["work_on_issues_default"] == DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert "{{issues}}" in DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert "gh issue view" in DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert "one pull request" in DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert "Closes #<number>" in DEFAULT_WORK_ON_ISSUES_TEMPLATE


def test_edits_persist_and_omitting_the_field_keeps_them(client):
    saved = _put(client, work_on_issues_template="Fix these:\n{{issues}}").json()
    assert saved["work_on_issues_template"] == "Fix these:\n{{issues}}"
    assert saved["work_on_issues_default"] == DEFAULT_WORK_ON_ISSUES_TEMPLATE
    # An older client that does not know the field must not erase the template.
    assert _put(client).json()["work_on_issues_template"] == "Fix these:\n{{issues}}"
    assert client.get("/api/settings").json()["work_on_issues_template"] == "Fix these:\n{{issues}}"


def test_saving_the_default_text_follows_future_defaults(client):
    _put(client, work_on_issues_template="Custom {{issues}}")
    reset = _put(client, work_on_issues_template=DEFAULT_WORK_ON_ISSUES_TEMPLATE + "\n").json()
    assert reset["work_on_issues_template"] == DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert client.store.get_factory_settings().work_on_issues_template is None


def test_empty_or_oversized_templates_are_rejected_and_nothing_changes(client):
    _put(client, work_on_issues_template="Keep {{issues}}")
    response = _put(client, work_on_issues_template="  \n ")
    assert response.status_code == 400 and "cannot be empty" in response.json()["detail"]
    assert _put(client, work_on_issues_template="x" * (WORK_ON_ISSUES_MAX_LENGTH + 1)).status_code == 422
    assert client.get("/api/settings").json()["work_on_issues_template"] == "Keep {{issues}}"


def test_template_is_shared_with_the_other_settings_in_one_record(client):
    _put(client, work_on_issues_template="Shared {{issues}}")
    record = client.store.get_factory_settings()
    assert (record.writing_model, record.default_repository) == (MODEL, "owner/app")
    assert record.work_on_issues_template == "Shared {{issues}}"
