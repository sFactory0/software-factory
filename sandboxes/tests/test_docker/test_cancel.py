"""Docker Cloud cancellation: before and after the resource exists."""

from __future__ import annotations

import time

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.docker import _cancel, _control, _launch_store


def _record(store, **fields):
    record = _launch_store.DockerLaunchRecord(launch_id="launch-1", **fields)
    _launch_store.create(store, record)
    return record


def _wait(store, status: str):
    deadline = time.monotonic() + 5
    record = None
    while time.monotonic() < deadline:
        record = _launch_store.get(store, "launch-1")
        if record and record.status == status:
            return record
        time.sleep(0.05)
    return record


def test_cancel_marks_the_launch_then_deletes_and_settles(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_id="docker-uid-1", sandbox_name="box-abc123")
    deleted: list[str] = []
    monkeypatch.setattr("sandbox.docker._launch._client", lambda: object())
    monkeypatch.setattr("sandbox.docker._launch._reattach_signins", lambda *args, **kwargs: [])
    monkeypatch.setattr(_cancel, "_delete", lambda store, record: deleted.append(record.sandbox_id))

    result = _cancel.request(store, "launch-1")

    assert result.status == "cancelling"
    record = _wait(store, "cancelled")
    assert deleted == ["docker-uid-1"]
    assert record is not None and record.status == "cancelled"


def test_cancel_before_a_resource_exists_releases_leases_and_revokes_github(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", provider_leases=[{"provider": "codex", "sign_in_id": "sign-in-1"}])
    released: list[str] = []
    revoked: list[str] = []
    monkeypatch.setattr(_cancel, "_release_launch_signins", lambda store, record: released.append(record.launch_id))
    monkeypatch.setattr(_cancel, "_revoke_github", lambda record: revoked.append(record.sandbox_id or "docker-"))
    monkeypatch.setattr(
        "sandbox.docker._launch._providers.release_host_signins",
        lambda leases: released.append("leases"),
    )
    monkeypatch.setattr("sandbox.docker._launch._reattach_signins", lambda *args, **kwargs: [])

    _cancel.request(store, "launch-1")
    record = _wait(store, "cancelled")

    assert released == ["launch-1"]
    assert revoked == ["docker-"]
    assert record is not None and record.status == "cancelled"


def test_cancel_deletes_the_uid_and_releases_saved_leases(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_id="docker-uid-1", sandbox_name="box-abc123")

    class FakeClient:
        def __init__(self):
            self.deleted: list[str] = []

        def delete_sandbox(self, sandbox):
            self.deleted.append(sandbox)
            return True

    client = FakeClient()
    lease = object()
    released: list[tuple[list[str], list[str]]] = []
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.docker._launch._client", lambda: client)
    monkeypatch.setattr("sandbox.docker._launch._reattach_signins", lambda *args, **kwargs: [lease])
    monkeypatch.setattr(
        "sandbox.docker._providers.save_signins",
        lambda client, sandbox, leases, release=False: {"saved": ["codex"], "held": []},
    )
    monkeypatch.setattr(
        "sandbox.docker._providers.release_saved",
        lambda leases, saved, held: released.append((saved, held)),
    )
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: revoked.append(sandbox_id) or {})

    _cancel.request(store, "launch-1")
    record = _wait(store, "cancelled")

    assert client.deleted == ["uid-1"]
    assert released == [(["codex"], [])]
    assert revoked == ["docker-uid-1"]
    assert record is not None and record.status == "cancelled"


def test_cancel_reports_pending_cleanup_when_docker_cannot_be_reached(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_id="docker-uid-1", sandbox_name="box-abc123")

    def fail(store, record):
        raise RuntimeError("Docker Cloud is offline")

    monkeypatch.setattr(_cancel, "_delete", fail)

    _cancel.request(store, "launch-1")
    record = _wait(store, "cleanup_pending")

    assert record is not None and record.status == "cleanup_pending"
    assert "offline" in (record.error or "")


def test_a_finished_launch_is_not_cancelled(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="ready", sandbox_id="docker-uid-1")

    with pytest.raises(_cancel.CancelError, match="already finished"):
        _cancel.request(store, "launch-1")


def test_cancel_is_idempotent_after_a_terminal_state(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="cancelled")

    result = _cancel.request(store, "launch-1")

    assert result.status == "cancelled"


def test_cancel_registered_control_is_signalled(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_id="docker-uid-1", sandbox_name="box-abc123")
    # The cleanup thread must not reach the real Docker client from a unit test; a settled status ends the wait.
    monkeypatch.setattr(_cancel, "_delete", lambda store, record: None)
    control = _control.register("launch-1")
    try:
        _cancel.request(store, "launch-1")
        assert control.cancelled.is_set()
        _wait(store, "cancelled")
    finally:
        _control.unregister("launch-1")
