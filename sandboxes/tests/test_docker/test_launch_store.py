"""Docker Cloud launch records: transitions, redaction, and retention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sandbox.apps._store import FactoryStateStore
from sandbox.docker import _launch_store
import pytest

pytestmark = pytest.mark.slow_sandbox


def _record(launch_id="launch-1", **fields):
    return _launch_store.DockerLaunchRecord(launch_id=launch_id, **fields)


def test_a_launch_record_replays_redacted_logs_and_terminal_state(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())

    _launch_store.append(store, "launch-1", ["pull started", "pair#token=secret-value"])
    _launch_store.append(store, "launch-1", ["authorization: Bearer abcdefghijklmnop"])
    _launch_store.update(store, "launch-1", status="ready", phase="ready", label="Ready")

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.logs == ["pull started", "pair#token=…", "authorization: Bearer …"]
    assert record.terminal


def test_the_recorder_publishes_and_persists_a_transcript(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())
    published: list[str] = []
    recorder = _launch_store.LaunchRecorder(store, "launch-1", publish=published.append)

    recorder.phase("image", "Checking the image")
    for index in range(20):
        recorder.log(f"line {index}")
    recorder.succeed({"sandbox_id": "docker-uid-1", "expires_at": "2026-12-15T00:00:00Z"})

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.status == "ready"
    assert record.response == {"sandbox_id": "docker-uid-1", "expires_at": "2026-12-15T00:00:00Z"}
    assert record.expires_at == "2026-12-15T00:00:00Z"
    assert "Checking the image" in record.logs
    assert published[0] == "Checking the image"
    assert len([line for line in record.logs if line.startswith("line ")]) == 20


def test_the_recorder_records_the_sandbox_identity_and_provider_leases(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())
    recorder = _launch_store.LaunchRecorder(store, "launch-1")

    recorder.sandbox_id("docker-uid-1")
    recorder.sandbox("box-abc123", sandbox_id="docker-uid-1")
    recorder.provider_leases([{"provider": "codex", "sign_in_id": "sign-in-1"}])

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.sandbox_id == "docker-uid-1"
    assert record.sandbox_name == "box-abc123"
    assert record.provider_leases == [{"provider": "codex", "sign_in_id": "sign-in-1"}]


def test_a_cancelled_record_is_never_overwritten_by_a_worker(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record(status="cancelling"))
    recorder = _launch_store.LaunchRecorder(store, "launch-1")

    recorder.phase("pair", "Minting the Pairing URL")
    recorder.fail("late failure")
    recorder.succeed({"sandbox_id": "docker-uid-1"})

    record = _launch_store.get(store, "launch-1")
    assert record is not None
    assert record.status == "cancelling"
    assert "Minting the Pairing URL" in record.logs


def test_failure_and_cleanup_details_are_redacted(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record())
    recorder = _launch_store.LaunchRecorder(store, "launch-1")

    recorder.fail("capability token=supersecretvalue failed")
    record = _launch_store.get(store, "launch-1")
    assert record is not None and record.status == "failed"
    assert "supersecretvalue" not in (record.error or "")

    recorder.cleanup_pending("Bearer abcdefghijklmnop still valid")
    record = _launch_store.get(store, "launch-1")
    assert record is not None and record.status == "cleanup_pending"
    assert "abcdefghijklmnop" not in (record.error or "")


def test_active_lists_only_unfinished_records(tmp_path):
    store = FactoryStateStore(tmp_path)
    _launch_store.create(store, _record("running", status="running"))
    _launch_store.create(store, _record("ready", status="ready"))
    _launch_store.create(store, _record("pending", status="cleanup_pending"))

    assert [record.launch_id for record in _launch_store.active(store)] == ["running"]


def test_prune_removes_only_old_terminal_records(tmp_path):
    store = FactoryStateStore(tmp_path)
    old = _record("old", status="ready", updated_at=(datetime.now(UTC) - timedelta(days=3)).isoformat())
    _launch_store.create(store, old)

    assert _launch_store.prune(store) == 1
    _launch_store.create(store, _record("live", status="running"))
    assert _launch_store.get(store, "old") is None
    assert _launch_store.get(store, "live") is not None
    assert _launch_store.prune(store) == 0


def test_with_logs_keeps_the_most_recent_lines():
    record = _record(logs=["old"])

    updated = record.with_logs(["new", "newer"])

    assert updated.logs == ["old", "new", "newer"]
    assert record.logs == ["old"]
