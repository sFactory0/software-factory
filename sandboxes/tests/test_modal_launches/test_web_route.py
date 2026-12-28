"""Fresh-sandbox Modal stream route: tracked API, keepalive replay, idempotency, and grants."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from sandbox.apps._store import get_default_store
from sandbox.core import LaunchResponse
from sandbox.host_api._grants import direct_route_allowed
from sandbox.modal_launches import _store
from sandbox.web import app
import pytest

pytestmark = pytest.mark.slow_sandbox


def _events(text: str):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def _response(sandbox_id: str = "sb-web") -> LaunchResponse:
    return LaunchResponse(
        sandbox_id=sandbox_id,
        app_name="demo",
        sandbox_name="demo-1234",
        backend="modal",
        t3_url=f"https://t3.example/{sandbox_id}",
    )


def test_modal_stream_uses_the_tracked_api_and_keeps_the_stream_alive(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "fixture")
    monkeypatch.setattr("sandbox.modal_launches._api.KEEPALIVE_SECONDS", 0)
    monkeypatch.setattr("sandbox.modal_launches._api.POLL_SECONDS", 0)
    monkeypatch.setattr("sandbox.modal_launches._api.start_background", lambda target, label: target())
    monkeypatch.setattr(
        "sandbox.launcher.launch_sandbox",
        lambda req, client=None, log_cb=None: (MagicMock(), _response()),
    )

    res = TestClient(app).post(
        "/api/sandboxes/stream",
        auth=("operator", "fixture"),
        json={"mode": "repo", "repo": "software-factory", "launch_id": "launch-web-12345678"},
    )

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-store"
    assert ": keepalive\n\n" in res.text
    events = _events(res.text)
    assert events[0] == {
        "type": "started",
        "launch_id": "launch-web-12345678",
        "launch_api": "/api/modal-launches",
    }
    assert events[-1]["type"] == "done"
    assert events[-1]["response"]["sandbox_id"] == "sb-web"
    record = _store.get(get_default_store(), "launch-web-12345678")
    assert record is not None and record.status == "ready"
    assert record.sandbox_id == "sb-web"


def test_repeated_modal_stream_posts_with_one_launch_id_create_one_sandbox(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "fixture")
    monkeypatch.setattr("sandbox.modal_launches._api.start_background", lambda target, label: target())
    launches: list = []

    def fake_launch(req, client=None, log_cb=None):
        launches.append(req)
        return MagicMock(), _response("sb-once")

    monkeypatch.setattr("sandbox.launcher.launch_sandbox", fake_launch)
    payload = {"mode": "repo", "repo": "software-factory", "launch_id": "launch-repeat-123"}

    first = TestClient(app).post("/api/sandboxes/stream", auth=("operator", "fixture"), json=payload)
    second = TestClient(app).post("/api/sandboxes/stream", auth=("operator", "fixture"), json=payload)

    assert first.status_code == second.status_code == 200
    first_events, second_events = _events(first.text), _events(second.text)
    assert first_events[-1]["type"] == second_events[-1]["type"] == "done"
    assert first_events[0]["launch_id"] == second_events[0]["launch_id"] == "launch-repeat-123"
    assert len(launches) == 1
    matching = [record for record in _store._all(get_default_store()) if record.launch_id == "launch-repeat-123"]
    assert len(matching) == 1 and matching[0].status == "ready"


def test_invalid_payload_streams_an_error_without_creating_a_record(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "fixture")

    res = TestClient(app).post(
        "/api/sandboxes/stream",
        auth=("operator", "fixture"),
        json={"mode": "repo", "repo": ""},
    )

    assert res.status_code == 200
    assert _events(res.text) == [{
        "type": "error",
        "detail": "Target repository is required when launching a repository sandbox.",
    }]
    assert _store._all(get_default_store()) == []


def test_modal_launch_stream_grants_allow_stream_and_events_only():
    assert direct_route_allowed("GET", "/api/modal-launches/launch-1/stream")
    assert direct_route_allowed("GET", "/api/modal-launches/launch-1/events")
    assert not direct_route_allowed("GET", "/api/modal-launches/active")
