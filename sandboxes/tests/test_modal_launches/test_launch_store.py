"""Modal launch records: transitions, redaction, prompt log persistence, and retention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sandbox.apps._store import FactoryStateStore
from sandbox.core import LaunchResponse
from sandbox.modal_launches import _store
import pytest

pytestmark = pytest.mark.slow_sandbox


def _record(launch_id: str = "launch-1", **fields):
    return _store.ModalLaunchRecord(launch_id=launch_id, **fields)


def test_a_launch_record_replays_redacted_logs_and_terminal_state(tmp_path):
    store = FactoryStateStore(tmp_path)
    _store.create(store, _record())

    _store.append(store, "launch-1", ["pull started", "pair#token=secret-value"])
    _store.append(store, "launch-1", ["authorization: Bearer abcdefghijklmnop"])
    _store.update(store, "launch-1", status="ready", phase="ready", label="Ready")

    record = _store.get(store, "launch-1")
    assert record is not None
    assert record.logs == ["pull started", "pair#token=…", "authorization: Bearer …"]
    assert record.terminal


def test_the_recorder_persists_each_line_and_progress_without_waiting_for_a_batch(tmp_path):
    store = FactoryStateStore(tmp_path)
    _store.create(store, _record())
    published: list[str] = []
    recorder = _store.LaunchRecorder(store, "launch-1", publish=published.append)

    recorder.phase("launching", "Launching sandbox")
    recorder.log("first line")
    immediate = _store.get(store, "launch-1")
    assert immediate is not None
    assert immediate.status == "running"
    assert (immediate.phase, immediate.label) == ("launching", "Launching sandbox")
    assert immediate.logs == ["first line"]

    recorder.log("🚀 Instantiating Modal Sandbox container...")
    milestone = _store.get(store, "launch-1")
    assert milestone is not None
    assert (milestone.phase, milestone.label) == ("instantiating", "Instantiating Modal Sandbox container")
    assert milestone.logs[-1] == "🚀 Instantiating Modal Sandbox container..."
    assert published == ["first line", "🚀 Instantiating Modal Sandbox container..."]

    recorder.log("📦 Modal Sandbox container created: sb-123")
    milestone = _store.get(store, "launch-1")
    assert milestone is not None
    assert (milestone.phase, milestone.label) == ("created", "Modal Sandbox container created")

    response = LaunchResponse(
        sandbox_id="sb-123",
        app_name="demo",
        sandbox_name="demo-1234",
        backend="modal",
        t3_url="https://t3.example/sb-123",
    )
    recorder.succeed(response)

    record = _store.get(store, "launch-1")
    assert record is not None and record.terminal
    assert (record.status, record.phase, record.label) == ("ready", "ready", "Ready")
    assert record.sandbox_id == "sb-123"
    assert record.sandbox_name == "demo-1234"
    assert record.response["sandbox_id"] == "sb-123"
    assert record.response["t3_url"] == "https://t3.example/sb-123"


def test_failure_persists_redacted_structured_and_text_details(tmp_path):
    store = FactoryStateStore(tmp_path)
    _store.create(store, _record("structured"))
    recorder = _store.LaunchRecorder(store, "structured")
    refusal = {
        "code": "sign_in_unavailable",
        "message": "The selected Codex account Work is unavailable (all_in_use).",
        "provider": "codex",
        "account_id": "ca-work",
        "account_name": "Work",
        "reason": "all_in_use",
    }

    recorder.fail(refusal["message"], error_detail=refusal)

    record = _store.get(store, "structured")
    assert record is not None and record.status == "failed"
    assert (record.phase, record.label) == ("failed", "Launch failed")
    assert record.error == refusal["message"]
    assert record.error_detail == refusal

    _store.create(store, _record("secret"))
    _store.LaunchRecorder(store, "secret").fail(
        "capability token=supersecretvalue failed", error_detail="Bearer abcdefghijklmnop",
    )
    record = _store.get(store, "secret")
    assert record is not None
    assert "supersecretvalue" not in (record.error or "")
    assert record.error_detail == "Bearer …"


def test_prune_removes_only_old_terminal_records_when_creating(tmp_path):
    store = FactoryStateStore(tmp_path)
    old_time = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    _store.create(store, _record("old-running", status="running", updated_at=old_time))
    _store.create(store, _record("old-ready", status="ready", updated_at=old_time))

    _store.create(store, _record("live", status="running"))

    assert _store.get(store, "old-ready") is None
    assert _store.get(store, "old-running") is not None
    assert _store.get(store, "live") is not None
    assert _store.prune(store) == 0
