from __future__ import annotations

import json

from sandbox.apps._store import FactoryStateStore
from sandbox.openshell import _api, _launch_store


def _events(lines):
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


def _record(store, **fields):
    record = _launch_store.OpenShellLaunchRecord(
        launch_id="launch-1",
        device_id="device-1",
        device_name="operator-laptop",
        **fields,
    )
    _launch_store.create(store, record)


def test_launch_events_replay_the_transcript_then_the_result(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, logs=["one", "two"], status="ready", response={"sandbox_id": "openshell-device-1-box"})

    events = _events(list(_api.event_lines(store, "launch-1")))

    assert events[0] == {"type": "started", "launch_id": "launch-1"}
    assert [event["message"] for event in events if event["type"] == "log"] == ["one", "two"]
    assert events[-1] == {"type": "done", "response": {"sandbox_id": "openshell-device-1-box"}}


def test_launch_events_report_failure_and_cancellation(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="failed", error="image is not published")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "error", "detail": "image is not published"}

    _launch_store.update(store, "launch-1", status="cancelled", error="Launch cancelled.")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "cancelled", "detail": "Launch cancelled."}

    _launch_store.update(store, "launch-1", status="cleanup_pending", error="device offline")
    events = _events(list(_api.event_lines(store, "launch-1")))
    assert events[-1] == {"type": "cleanup_pending", "detail": "device offline"}


def test_a_missing_launch_reports_an_error():
    import tempfile

    store = FactoryStateStore(tempfile.mkdtemp())
    events = _events(list(_api.event_lines(store, "missing")))
    assert events[-1] == {"type": "error", "detail": "This launch is no longer available."}
