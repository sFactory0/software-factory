"""Docker Cloud launch API: durable records, SSE replay, and feature recording."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from sandbox.apps._store import FactoryStateStore
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.docker import _api, _launch_store
from sandbox.docker._errors import DockerError

pytestmark = pytest.mark.slow_sandbox


def _events(lines):
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


def _record(store, **fields):
    record = _launch_store.DockerLaunchRecord(launch_id="launch-1", **fields)
    _launch_store.create(store, record)
    return record


def _response() -> LaunchResponse:
    return LaunchResponse(
        sandbox_id="docker-uid-1",
        app_name="box",
        sandbox_name="box-abc123",
        backend="docker",
        t3_url="https://uid-1-3775.docker.example",
        t3_port=3775,
        t3_pair_url="https://uid-1-3775.docker.example/pair#token=pair",
        expires_at="2026-12-15T00:00:00Z",
    )


def test_launch_events_replay_the_transcript_then_the_result(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, logs=["one", "two"], status="ready", response={"sandbox_id": "docker-uid-1"})

    events = _events(list(_api.event_lines(store, "launch-1")))

    assert events[0] == {"type": "started", "launch_id": "launch-1", "launch_api": "/api/docker-launches"}
    assert [event["message"] for event in events if event["type"] == "log"] == ["one", "two"]
    assert events[-1] == {"type": "done", "response": {"sandbox_id": "docker-uid-1"}}


def test_launch_events_report_failure_cancellation_and_pending_cleanup(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="failed", error="image is not published")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "error", "detail": "image is not published"}

    _launch_store.update(store, "launch-1", status="cancelled", error="Launch cancelled.")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "cancelled", "detail": "Launch cancelled."}

    _launch_store.update(store, "launch-1", status="cleanup_pending", error="Docker Cloud is offline")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "cleanup_pending", "detail": "Docker Cloud is offline"}


def test_a_missing_launch_reports_an_error(tmp_path):
    store = FactoryStateStore(tmp_path)
    events = _events(list(_api.event_lines(store, "missing")))
    assert events[-1] == {"type": "error", "detail": "This launch is no longer available."}


def test_start_records_the_launch_and_its_features(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    response = _response()
    recorded: dict[str, object] = {}
    calls: list[dict] = []

    def fake_launch(req, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(response=response)

    def record_features(req, launch_response, *, profile, origin, log_cb):
        recorded.update({"req": req, "response": launch_response, "profile": profile, "origin": origin, "log_cb": log_cb})

    monkeypatch.setattr("sandbox.docker._launch.launch", fake_launch)
    monkeypatch.setattr("sandbox.docker._api.start_background", lambda target, label: target())
    monkeypatch.setattr("sandbox._outcomes._record_features", record_features)

    launch_id = _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-12345678")

    record = _launch_store.get(store, launch_id)
    assert record is not None and record.status == "ready"
    assert record.response["sandbox_id"] == "docker-uid-1"
    assert record.expires_at == "2026-12-15T00:00:00Z"
    assert calls[0]["defer_success"] is True
    assert recorded["profile"] is None
    assert recorded["origin"] == "sandboxes"
    assert recorded["response"] is response
    assert callable(recorded["log_cb"])


def test_start_only_auto_links_when_t3_connect_is_requested(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    link_calls: list[bool] = []

    def fake_auto_link(response, *, enabled, profile, log_cb, backend="modal"):
        link_calls.append(enabled)
        return response

    monkeypatch.setattr("sandbox.docker._launch.launch", lambda req, **kwargs: SimpleNamespace(response=_response()))
    monkeypatch.setattr("sandbox.docker._api.start_background", lambda target, label: target())
    monkeypatch.setattr("sandbox._outcomes._record_features", lambda *args, **kwargs: None)
    monkeypatch.setattr("sandbox.t3_connect.auto_link_launch", fake_auto_link)

    _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-link-default")
    _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-link-false", t3_connect=False)
    _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-link-true", t3_connect=True)

    assert link_calls == [False, False, True]


def test_start_refuses_a_duplicate_launch_id(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store)

    with pytest.raises(HTTPException) as caught:
        _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-1")

    assert caught.value.status_code == 409


def test_start_records_a_worker_failure(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)

    def fail(req, **kwargs):
        raise DockerError("Docker Cloud refused the sandbox")

    monkeypatch.setattr("sandbox.docker._launch.launch", fail)
    monkeypatch.setattr("sandbox.docker._api.start_background", lambda target, label: target())

    launch_id = _api.start(store, LaunchRequest(backend="docker"), launch_id="launch-12345678")

    record = _launch_store.get(store, launch_id)
    assert record is not None and record.status == "failed"
    assert "refused the sandbox" in (record.error or "")


def test_active_lists_only_unfinished_launches(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running")
    _launch_store.create(store, _launch_store.DockerLaunchRecord(launch_id="launch-2", status="ready"))

    listed = _api.active(store)["launches"]

    assert [record["launch_id"] for record in listed] == ["launch-1"]


def test_get_and_cancel_report_a_missing_launch(tmp_path):
    store = FactoryStateStore(tmp_path)

    with pytest.raises(HTTPException) as caught:
        _api.get(store, "missing")
    assert caught.value.status_code == 404

    with pytest.raises(HTTPException) as caught:
        _api.cancel(store, "missing")
    assert caught.value.status_code == 404
