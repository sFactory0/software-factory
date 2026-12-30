"""Tracked Modal launch API: durable records, SSE replay, idempotent start, and failures."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.modal_launches import _api, _store

pytestmark = pytest.mark.slow_sandbox


def _events(lines):
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


def _record(store, launch_id: str = "launch-1", **fields):
    record = _store.ModalLaunchRecord(launch_id=launch_id, **fields)
    _store.create(store, record)
    return record


def _response(sandbox_id: str = "sb-1") -> LaunchResponse:
    return LaunchResponse(
        sandbox_id=sandbox_id,
        app_name="demo",
        sandbox_name="demo-1234",
        backend="modal",
        t3_url=f"https://t3.example/{sandbox_id}",
    )


def _sync_start(monkeypatch):
    monkeypatch.setattr("sandbox.modal_launches._api.start_background", lambda target, label: target())


def test_launch_events_replay_the_transcript_then_the_result(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, logs=["one", "two"], status="ready", phase="ready", label="Ready", response={"sandbox_id": "sb-1"})

    events = _events(list(_api.event_lines(store, "launch-1")))

    assert events[0] == {"type": "started", "launch_id": "launch-1", "launch_api": "/api/modal-launches"}
    assert [event["message"] for event in events if event["type"] == "log"] == ["one", "two"]
    assert events[-1] == {"type": "done", "response": {"sandbox_id": "sb-1"}}


def test_launch_events_report_failure_text_and_structured_refusal(tmp_path):
    store = FactoryStateStore(tmp_path)
    refusal = {
        "code": "sign_in_unavailable",
        "message": "The selected Codex account Work is unavailable (all_in_use).",
        "provider": "codex",
        "account_id": "ca-work",
        "account_name": "Work",
        "reason": "all_in_use",
    }
    _record(store, "launch-text", status="failed", error="image is not published", error_detail="image is not published")
    _record(store, "launch-dict", status="failed", error=refusal["message"], error_detail=refusal)
    _record(store, "launch-plain", status="failed")

    text_events = _events(list(_api.event_lines(store, "launch-text")))
    assert text_events[-1] == {"type": "error", "detail": "image is not published"}

    dict_events = _events(list(_api.event_lines(store, "launch-dict")))
    assert dict_events[-1] == {"type": "error", "detail": refusal}

    plain_events = _events(list(_api.event_lines(store, "launch-plain")))
    assert plain_events[-1] == {"type": "error", "detail": "The Modal launch failed."}


def test_a_missing_launch_reports_an_error(tmp_path):
    store = FactoryStateStore(tmp_path)

    events = _events(list(_api.event_lines(store, "missing")))

    assert events == [
        {"type": "started", "launch_id": "missing", "launch_api": "/api/modal-launches"},
        {"type": "error", "detail": "This launch is no longer available."},
    ]


def test_launch_routes_set_no_store_and_active_lists_only_unfinished_records(tmp_path):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    _record(store, "launch-running", status="running", phase="launching", label="Launching sandbox")
    _record(store, "launch-ready", status="ready", phase="ready", label="Ready", response={"sandbox_id": "sb-1"})
    app = FastAPI()
    app.include_router(_api.router)
    client = TestClient(app)

    active = client.get("/api/modal-launches/active")
    assert active.status_code == 200
    assert active.headers["cache-control"] == "no-store"
    assert [record["launch_id"] for record in active.json()["launches"]] == ["launch-running"]
    assert active.json()["launches"][0]["phase"] == "launching"

    record = client.get("/api/modal-launches/launch-running")
    assert record.status_code == 200
    assert record.headers["cache-control"] == "no-store"
    assert record.json()["label"] == "Launching sandbox"

    missing = client.get("/api/modal-launches/missing")
    assert missing.status_code == 404
    assert missing.headers["cache-control"] == "no-store"
    assert missing.json()["detail"] == "This launch is no longer available."
    with pytest.raises(HTTPException) as caught:
        _api.get(store, "missing")
    assert caught.value.status_code == 404

    stream = client.get("/api/modal-launches/launch-ready/stream")
    assert stream.status_code == 200
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.headers["cache-control"] == "no-store"
    assert _events(stream.text.splitlines())[-1] == {"type": "done", "response": {"sandbox_id": "sb-1"}}


def test_start_records_features_and_ready_state(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    response = _response("sb-created")
    launches: list[dict] = []

    def fake_launch(req, *, client=None, log_cb=None):
        launches.append({"req": req, "client": client, "log_cb": log_cb})
        if log_cb:
            log_cb("▶ Validating launch request...")
        return SimpleNamespace(), response

    monkeypatch.setattr("sandbox.launcher.launch_sandbox", fake_launch)
    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda profile: SimpleNamespace(name=profile))
    _sync_start(monkeypatch)

    launch_id = _api.start(
        store,
        LaunchRequest(backend="modal", name="demo"),
        launch_id="launch-12345678",
        profile="team-a",
        t3_connect=False,
    )

    record = _store.get(store, launch_id)
    assert record is not None
    assert (record.status, record.phase, record.label) == ("ready", "ready", "Ready")
    assert record.profile == "team-a"
    assert record.sandbox_id == "sb-created"
    assert record.sandbox_name == "demo-1234"
    assert record.response["sandbox_id"] == "sb-created"
    assert record.error is None and record.error_detail is None
    assert "▶ Validating launch request..." in record.logs
    assert launches[0]["req"].backend == "modal"
    assert launches[0]["client"] is not None
    features = store.list_sandbox_features()
    assert len(features) == 1
    assert (features[0].sandbox_id, features[0].origin, features[0].profile, features[0].backend) == (
        "sb-created", "sandboxes", "team-a", "modal",
    )


def test_start_is_idempotent_for_the_same_launch_id(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    launches: list[LaunchRequest] = []
    starts: list[str] = []

    def fake_launch(req, **kwargs):
        launches.append(req)
        return SimpleNamespace(), _response("sb-single")

    def fake_start(target, label):
        starts.append(label)
        target()

    monkeypatch.setattr("sandbox.launcher.launch_sandbox", fake_launch)
    monkeypatch.setattr("sandbox.modal_launches._api.start_background", fake_start)
    req = LaunchRequest(backend="modal", name="demo")

    first = _api.start(store, req, launch_id="launch-12345678")
    second = _api.start(store, req, launch_id="launch-12345678")

    assert first == second == "launch-12345678"
    assert len(launches) == 1
    assert len(starts) == 1
    records = _store._all(store)
    assert len(records) == 1 and records[0].status == "ready"


def test_start_replaces_an_invalid_launch_id_with_a_generated_one(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    monkeypatch.setattr("sandbox._outcomes.launch", lambda req, **kwargs: _response())
    _sync_start(monkeypatch)

    launch_id = _api.start(store, LaunchRequest(backend="modal"), launch_id="bad id")

    assert launch_id != "bad id"
    assert re.fullmatch(r"[A-Za-z0-9_-]{8,64}", launch_id)
    assert _store.get(store, launch_id) is not None


def test_start_persists_a_structured_sign_in_refusal(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    refusal = {
        "code": "sign_in_unavailable",
        "message": "The selected Codex account Work is unavailable (all_in_use).",
        "provider": "codex",
        "account_id": "ca-work",
        "account_name": "Work",
        "reason": "all_in_use",
    }

    def refuse(req, *, profile=None, log_cb=None, origin=None):
        raise HTTPException(409, refusal)

    monkeypatch.setattr("sandbox._outcomes.launch", refuse)
    _sync_start(monkeypatch)

    launch_id = _api.start(store, LaunchRequest(backend="modal"), launch_id="launch-refusal1")

    record = _store.get(store, launch_id)
    assert record is not None and record.status == "failed"
    assert (record.phase, record.label) == ("failed", "Launch failed")
    assert record.error == refusal["message"]
    assert record.error_detail == refusal
    events = _events(list(_api.event_lines(store, launch_id)))
    assert events[-1] == {"type": "error", "detail": refusal}


def test_start_persists_http_and_unexpected_worker_failures(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _sync_start(monkeypatch)

    def refuse(req, **kwargs):
        raise HTTPException(400, "Invalid launch options")

    monkeypatch.setattr("sandbox._outcomes.launch", refuse)
    _api.start(store, LaunchRequest(backend="modal"), launch_id="launch-httpfail1")
    record = _store.get(store, "launch-httpfail1")
    assert record is not None and record.status == "failed"
    assert record.error == "Invalid launch options"
    assert record.error_detail == "Invalid launch options"
    assert _events(list(_api.event_lines(store, "launch-httpfail1")))[-1] == {
        "type": "error", "detail": "Invalid launch options",
    }

    def explode(req, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("sandbox._outcomes.launch", explode)
    _api.start(store, LaunchRequest(backend="modal"), launch_id="launch-explode1")
    record = _store.get(store, "launch-explode1")
    assert record is not None and record.status == "failed"
    assert record.error == "Failed to launch sandbox: boom"
    assert record.error_detail is None
    assert _events(list(_api.event_lines(store, "launch-explode1")))[-1] == {
        "type": "error", "detail": "Failed to launch sandbox: boom",
    }


def test_start_records_progress_finalizing_and_auto_link_when_requested(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    launch_id = "launch-progress1"
    progress: list[tuple[str, str, str]] = []
    link_calls: list[dict] = []

    def fake_launch(req, *, profile=None, log_cb=None, origin=None):
        record = _store.get(store, launch_id)
        progress.append((record.status, record.phase, record.label))
        for line in (
            "▶ Validating launch request...",
            "🚀 Instantiating Modal Sandbox container...",
            "📦 Modal Sandbox container created: sb-progress",
            "🌐 Resolving network tunnels and connection endpoints...",
            "✨ Sandbox launched successfully! All background services active.",
        ):
            log_cb(line)
            record = _store.get(store, launch_id)
            progress.append((record.status, record.phase, record.label))
        return _response("sb-progress")

    def fake_auto_link(response, *, enabled, profile, log_cb):
        record = _store.get(store, launch_id)
        link_calls.append({
            "enabled": enabled,
            "profile": profile,
            "status": record.status,
            "phase": record.phase,
            "label": record.label,
        })
        log_cb("T3 Connect linking requested. The sandbox is ready to use.")
        return response

    monkeypatch.setattr("sandbox._outcomes.launch", fake_launch)
    monkeypatch.setattr("sandbox.t3_connect.auto_link_launch", fake_auto_link)
    _sync_start(monkeypatch)

    _api.start(store, LaunchRequest(backend="modal", name="demo"), launch_id=launch_id, profile="team-a", t3_connect=True)

    assert progress == [
        ("running", "launching", "Launching sandbox"),
        ("running", "validating", "Validating launch request"),
        ("running", "instantiating", "Instantiating Modal Sandbox container"),
        ("running", "created", "Modal Sandbox container created"),
        ("running", "tunnels", "Resolving network tunnels and connection endpoints"),
        ("running", "success", "Sandbox launched successfully"),
    ]
    assert link_calls == [{
        "enabled": True,
        "profile": "team-a",
        "status": "running",
        "phase": "finalizing",
        "label": "Finalizing launch",
    }]
    record = _store.get(store, launch_id)
    assert record is not None
    assert (record.status, record.phase, record.label) == ("ready", "ready", "Ready")
    assert "T3 Connect linking requested. The sandbox is ready to use." in record.logs


@pytest.mark.parametrize(("kwargs", "backend", "expected"), [
    ({}, "modal", False),
    ({"t3_connect": False}, "modal", False),
    ({"t3_connect": True}, "modal", True),
    ({"t3_connect": True}, "openshell", False),
])
def test_start_only_requests_auto_link_when_explicitly_enabled_for_modal(
    tmp_path, monkeypatch, kwargs, backend, expected,
):
    store = FactoryStateStore(tmp_path)
    link_calls: list[bool] = []

    def fake_launch(req, **launch_kwargs):
        return _response("sb-link")

    def fake_auto_link(response, *, enabled, profile, log_cb):
        link_calls.append(enabled)
        return response

    monkeypatch.setattr("sandbox._outcomes.launch", fake_launch)
    monkeypatch.setattr("sandbox.t3_connect.auto_link_launch", fake_auto_link)
    _sync_start(monkeypatch)
    label = "default" if "t3_connect" not in kwargs else str(kwargs["t3_connect"]).lower()

    _api.start(store, LaunchRequest(backend=backend, name="demo"), launch_id=f"launch-link-{backend}-{label}", **kwargs)

    assert link_calls == [expected]


def test_start_marks_record_failed_when_the_worker_cannot_start(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)

    def fail_start(target, label):
        raise RuntimeError("thread limit")

    monkeypatch.setattr("sandbox.modal_launches._api.start_background", fail_start)

    with pytest.raises(RuntimeError, match="thread limit"):
        _api.start(store, LaunchRequest(backend="modal"), launch_id="launch-noworker1")

    record = _store.get(store, "launch-noworker1")
    assert record is not None and record.status == "failed"
    assert (record.phase, record.label) == ("failed", "Launch failed")
    assert record.error == "The Factory Backend could not start the launch worker."
    assert _api.start(store, LaunchRequest(backend="modal"), launch_id="launch-noworker1") == "launch-noworker1"
