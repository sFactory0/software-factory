from __future__ import annotations

import time

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.openshell import _cancel, _control, _launch_store


def _record(store, **fields):
    values = {"sandbox_name": "box-1", **fields}
    _launch_store.create(store, _launch_store.OpenShellLaunchRecord(
        launch_id="launch-1",
        device_id="device-1",
        device_name="operator-laptop",
        **values,
    ))


def test_cancel_marks_the_launch_then_cleans_up_and_settles(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running")
    _control.register("launch-1")
    deleted = []
    monkeypatch.setattr(_cancel, "_delete", lambda store, record: deleted.append(record.sandbox_name))

    result = _cancel.request(store, "launch-1")

    assert result.status == "cancelling"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        record = _launch_store.get(store, "launch-1")
        if record and record.status == "cancelled":
            break
        time.sleep(0.05)
    assert deleted == ["box-1"]
    assert record is not None and record.status == "cancelled"
    _control.unregister("launch-1")


def test_cancel_reports_pending_cleanup_when_the_device_cannot_be_reached(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running")
    _control.register("launch-1")

    def fail(store, record):
        raise RuntimeError("device offline")

    monkeypatch.setattr(_cancel, "_delete", fail)
    _cancel.request(store, "launch-1")

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        record = _launch_store.get(store, "launch-1")
        if record and record.status == "cleanup_pending":
            break
        time.sleep(0.05)
    assert record is not None and record.status == "cleanup_pending"
    assert "device offline" in (record.error or "")
    _control.unregister("launch-1")


def test_cancel_saves_and_releases_provider_leases_after_the_sandbox_is_gone(tmp_path, monkeypatch):
    from types import SimpleNamespace

    store = FactoryStateStore(tmp_path)
    record = _launch_store.OpenShellLaunchRecord(
        launch_id="launch-1",
        device_id="device-1",
        device_name="operator-laptop",
        sandbox_name="box-1",
        sandbox_id="openshell-device-1-box-1",
        provider_leases=[{"provider": "codex", "sign_in_id": "sign-in-1"}],
    )
    _launch_store.create(store, record)
    lease = SimpleNamespace(provider="codex", sign_in_id="sign-in-1")
    released: list[tuple[list[str], list[str]]] = []
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: object())
    monkeypatch.setattr("sandbox.openshell._launch._reattach_signins", lambda *args, **kwargs: [lease])
    monkeypatch.setattr(
        "sandbox.openshell._providers.save_signins",
        lambda *args, **kwargs: {"saved": ["codex"], "held": []},
    )
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "deleted")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "sandbox.openshell._providers.release_saved",
        lambda leases, saved, held: released.append((saved, held)),
    )

    _cancel._delete(store, record)

    assert released == [(["codex"], [])]


def test_cancel_before_a_sandbox_name_still_revokes_github_access(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_name=None, sandbox_id="openshell-device-1-box")
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda value: revoked.append(value))

    _cancel.request(store, "launch-1")

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        record = _launch_store.get(store, "launch-1")
        if record and record.status == "cancelled":
            break
        time.sleep(0.05)
    assert revoked == ["openshell-device-1-box"]
    assert record is not None and record.status == "cancelled"


def test_a_finished_launch_is_not_cancelled(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="ready")

    with pytest.raises(_cancel.CancelError, match="already finished"):
        _cancel.request(store, "launch-1")
