"""Deterministic real-state collaborators for the issue drafting API."""

from unittest.mock import MagicMock
import base64

import pytest
from fastapi.testclient import TestClient

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._state_rpc import FactoryStateClient, dispatch_state_operation
from sandbox.apps._store import FactoryStateStore
from sandbox.issues._github import IssueGitHub
from sandbox.issues._routes import service
from sandbox.issues._service import IssueService
from sandbox.issues._templates import FALLBACKS
from sandbox.web import app


@pytest.fixture
def setup(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    store.save_repo_catalog(RepositoryCatalogCache(org="owner", repos=[
        CachedGitHubRepo(full_name=f"owner/{name}", owner="owner", name=name) for name in ("app", "other")
    ]))
    remote = FactoryStateClient(lambda op, args, kwargs: dispatch_state_operation(store, op, args, kwargs))
    github = MagicMock(spec=IssueGitHub)
    github.templates.return_value = {kind: ("generic-" + kind, text) for kind, text in FALLBACKS.items()}
    github.labels.return_value = ["bug", "needs-triage"]
    github.create.return_value = {"number": 42, "html_url": "https://github.com/owner/app/issues/42"}
    github.reconcile.return_value = None
    refine = MagicMock(return_value=({"kind": "bug", "title": "Login fails", "body": "## Bug\nLogin fails.",
                                     "questions": ["What error appears?"]}, "primary-model"))
    backend = IssueService(remote, "owner", github, refine)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    app.dependency_overrides[service] = lambda: backend
    credentials = base64.b64encode(b"operator:password").decode()
    with TestClient(app, headers={"Authorization": f"Basic {credentials}"}) as client:
        yield store, backend, github, refine, client
    app.dependency_overrides.pop(service, None)


@pytest.fixture
def improved(setup):
    store, backend, *_ = setup
    record = backend.create({"repo": "owner/app", "raw_text": "Login fails"})
    record = backend.improve(record.id, record.version)
    return store.save_issue_draft(record.id, record.version, {
        **{key: getattr(record, key) for key in ("repo", "kind", "raw_text", "title", "body", "answers")},
        "acknowledge_unknowns": True,
    })
