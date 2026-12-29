"""The removed Scratchpad backend routes and packages are absent."""

from __future__ import annotations

import importlib.util

import pytest
from fastapi.testclient import TestClient

from sandbox.web_app import create_app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/scratchpad/notes"),
    ("GET", "/api/scratchpad/notes/note.md"),
    ("POST", "/api/scratchpad/notes"),
    ("DELETE", "/api/scratchpad/notes/note.md"),
    ("GET", "/api/scratchpad/issues"),
    ("POST", "/api/scratchpad/issues"),
    ("GET", "/api/scratchpad/issues/open"),
    ("POST", "/api/scratchpad/issues/draft/improve"),
])
def test_scratchpad_routes_are_gone(client, method, path):
    response = client.request(method, path, json={} if method == "POST" else None)
    assert response.status_code == 404


def test_scratchpad_and_issue_packages_are_deleted():
    assert importlib.util.find_spec("sandbox.scratchpad") is None
    assert importlib.util.find_spec("sandbox.issues") is None


def test_openapi_lists_no_scratchpad_routes():
    from sandbox.web import app

    assert not [path for path in app.openapi()["paths"] if path.startswith("/api/scratchpad")]
