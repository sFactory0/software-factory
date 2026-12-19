"""Issue Improvement Prompt in Factory Settings (ADR 0128): default, edits, reset and validation."""

import base64

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.web import app
from sandbox.writing_model._settings import (
    DEFAULT_ISSUE_IMPROVEMENT_PROMPT, ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH,
)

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


def test_default_carries_the_editorial_guidance_but_not_the_machine_contract(client):
    view = client.get("/api/settings").json()
    assert view["issue_improvement_prompt"] == view["issue_improvement_default"] == DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    for rule in ("invent facts", "Unknown", "N/A", "TBD", "empty heading", "proposal", "focused questions"):
        assert rule in DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    # The reply format and the untrusted-input rule are fixed in code, not offered for editing.
    assert "JSON" not in DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    assert "untrusted" not in DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    assert len(DEFAULT_ISSUE_IMPROVEMENT_PROMPT) < ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH


def test_a_saved_prompt_is_shared_and_an_omitted_one_keeps_it(client):
    saved = _put(client, issue_improvement_prompt="Be terse.").json()
    assert saved["issue_improvement_prompt"] == "Be terse."
    assert saved["issue_improvement_default"] == DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    # Older clients that do not send the field cannot erase it.
    assert _put(client).json()["issue_improvement_prompt"] == "Be terse."
    assert client.get("/api/settings").json()["issue_improvement_prompt"] == "Be terse."
    assert client.store.get_factory_settings().issue_improvement_prompt == "Be terse."


def test_text_identical_to_the_default_is_stored_as_use_the_default(client):
    _put(client, issue_improvement_prompt="Custom")
    reset = _put(client, issue_improvement_prompt=DEFAULT_ISSUE_IMPROVEMENT_PROMPT + "\n").json()
    assert reset["issue_improvement_prompt"] == DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    assert client.store.get_factory_settings().issue_improvement_prompt is None


def test_empty_and_oversized_prompts_are_rejected_and_the_saved_one_survives(client):
    _put(client, issue_improvement_prompt="Keep me")
    response = _put(client, issue_improvement_prompt="  \n ")
    assert response.status_code == 400
    assert "Issue Improvement Prompt" in response.json()["detail"]
    too_long = _put(client, issue_improvement_prompt="x" * (ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH + 1))
    assert too_long.status_code == 422
    assert client.get("/api/settings").json()["issue_improvement_prompt"] == "Keep me"


def test_the_prompt_and_the_work_on_issues_template_are_saved_independently(client):
    _put(client, issue_improvement_prompt="Terse", work_on_issues_template="Fix:\n{{issues}}")
    view = _put(client, issue_improvement_prompt="Verbose").json()
    assert view["work_on_issues_template"] == "Fix:\n{{issues}}"
    view = _put(client, work_on_issues_template="Other:\n{{issues}}").json()
    assert view["issue_improvement_prompt"] == "Verbose"
