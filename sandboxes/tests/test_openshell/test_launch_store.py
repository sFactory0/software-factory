from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sandbox.apps._store import FactoryStateStore
from sandbox.openshell import _launch_store
import pytest

pytestmark = pytest.mark.slow_sandbox


def _record(launch_id="launch-1", **fields):
    return _launch_store.OpenShellLaunchRecord(
        launch_id=launch_id,
        device_id="device-1",
        device_name="operator-laptop",
        **fields,
    )


def test_a_launch_record_replays_redacted_logs_and_terminal_state(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())

    _launch_store.append(store, "launch-1", ["pull started", "pair#token=secret-value"])
    _launch_store.update(store, "launch-1", status="ready", phase="ready", label="Ready")

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.logs == ["pull started", "pair#token=…"]
    assert record.terminal


def test_the_recorder_publishes_and_persists_a_transcript(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())
    published: list[str] = []
    recorder = _launch_store.LaunchRecorder(store, "launch-1", publish=published.append)

    recorder.phase("image", "Checking the image")
    for index in range(20):
        recorder.log(f"line {index}")
    recorder.succeed({"sandbox_id": "openshell-device-1-box"})

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.status == "ready"
    assert record.response == {"sandbox_id": "openshell-device-1-box"}
    assert "Checking the image" in record.logs
    assert published[0] == "Checking the image"
    assert len([line for line in record.logs if line.startswith("line ")]) == 20


def test_a_cancelled_record_is_never_overwritten_by_a_worker(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record(status="cancelling"))
    recorder = _launch_store.LaunchRecorder(store, "launch-1")

    recorder.phase("pair", "Minting the Pairing URL")
    recorder.fail("late failure")
    recorder.succeed({"sandbox_id": "box"})

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.status == "cancelling"
    assert "Minting the Pairing URL" in record.logs


def test_prune_removes_only_old_terminal_records(tmp_path):
    store = FactoryStateStore(tmp_path)
    old = _record("old", status="ready", updated_at=(datetime.now(UTC) - timedelta(days=3)).isoformat())
    _launch_store.create(store, old)
    live = _record("live", status="running")

    assert _launch_store.prune(store) == 1
    _launch_store.create(store, live)
    assert _launch_store.get(store, "old") is None
    assert _launch_store.get(store, "live") is not None
    assert _launch_store.prune(store) == 0
