from __future__ import annotations

import base64
import time

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.openshell import _cancel, _control, _launch_store
from sandbox.sign_in_consumers import live_leases
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


def _record(store, **fields):
    values = {"sandbox_name": "box-1", **fields}
    _launch_store.create(store, _launch_store.OpenShellLaunchRecord(
        launch_id="launch-1",
        device_id="device-1",
        device_name="operator-laptop",
        **values,
    ))


def _wait_for(store, status: str):
    deadline = time.monotonic() + 5
    record = None
    while time.monotonic() < deadline:
        record = _launch_store.get(store, "launch-1")
        if record and record.status == status:
            break
        time.sleep(0.05)
    return record


def test_cancel_marks_the_launch_then_cleans_up_and_settles(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running")
    _control.register("launch-1")
    deleted = []
    monkeypatch.setattr(_cancel, "_delete", lambda store, record: deleted.append(record.sandbox_name))

    result = _cancel.request(store, "launch-1")

    assert result.status == "cancelling"
    record = _wait_for(store, "cancelled")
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

    record = _wait_for(store, "cleanup_pending")
    assert record is not None and record.status == "cleanup_pending"
    assert "device offline" in (record.error or "")
    _control.unregister("launch-1")


def test_cancel_saves_the_rotation_and_releases_the_lease_after_the_sandbox_is_gone(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    signs = SignIns(store.database)
    account = signs.create_account("opencode", "Go")
    sign_in_id = account["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, {"key": b"synthetic-opencode-key-0001"})
    codex_account = signs.create_account("codex", "Work")
    codex = codex_account["sign_ins"][0]["id"]
    attempt = signs.begin_login(codex)
    signs.publish_login(codex, attempt["id"], {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'},
                        "user@example.test", "user@example.test")
    signs.lease("codex", consumer_kind="openshell_sandbox", consumer_label="OpenShell sandbox box-1",
                selection=codex, ttl_seconds=3600, external_ref="openshell-device-1-box-1")
    record = _launch_store.OpenShellLaunchRecord(
        launch_id="launch-1",
        device_id="device-1",
        device_name="operator-laptop",
        sandbox_name="box-1",
        sandbox_id="openshell-device-1-box-1",
        provider_leases=[{"provider": "codex", "sign_in_id": codex, "name": "Sign-in 1"}],
    )
    rotated = b'{"tokens":{"access_token":"new","refresh_token":"new-r"}}'
    commands: list[str] = []
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        "sandbox.openshell._providers._transport.run",
        lambda device, command, **kwargs: commands.append(command) or {"output": base64.b64encode(rotated).decode()},
    )
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "deleted")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)

    _cancel._delete(store, record)

    assert any("/.codex-profile/auth.json" in command for command in commands)
    assert live_leases(signs, consumer_kind="openshell_sandbox", external_ref="openshell-device-1-box-1") == []
    reread = signs.lease("codex", consumer_kind="quota_refresher", consumer_label="check",
                         selection=codex, ttl_seconds=60)
    assert reread.files["auth.json"] == rotated
    reread.release()


def test_cancel_before_a_sandbox_name_still_revokes_github_access(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    _record(store, status="running", sandbox_name=None, sandbox_id="openshell-device-1-box")
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda value: revoked.append(value))

    _cancel.request(store, "launch-1")

    record = _wait_for(store, "cancelled")
    assert revoked == ["openshell-device-1-box"]
    assert record is not None and record.status == "cancelled"


def test_a_finished_launch_is_not_cancelled(tmp_path):
    store = FactoryStateStore(tmp_path)
    _record(store, status="ready")

    with pytest.raises(_cancel.CancelError, match="already finished"):
        _cancel.request(store, "launch-1")
