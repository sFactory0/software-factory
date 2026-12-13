"""OpenShell Provider attachments: Host Sign-in leases, previews, and credential staging."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from sandbox.host_signins import HostSignInStore
from sandbox.openshell import _providers
from sandbox.trusted_devices._models import DeviceRecord


def _device() -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": "x86_64"},
        device={"hostname": "laptop"},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


def _host_store(tmp_path):
    signins = HostSignInStore(str(tmp_path / "factory.db"))
    return SimpleNamespace(database=signins.database), signins


def _publish(store, provider: str, name: str, content: bytes) -> str:
    row = store.create(provider, name)
    attempt = store.begin_attempt(row["id"])
    files = {"auth.json": content} if provider == "codex" else {".credentials.json": content, ".claude.json": b"{}"}
    store.publish_login(row["id"], attempt["id"], files, f"{name.lower()}@example.test")
    return row["id"]


def test_claim_uses_the_first_ready_sign_in_and_keeps_a_name(tmp_path):
    wrapper, store = _host_store(tmp_path)
    sign_in_id = _publish(store, "codex", "Work", b'{"tokens":{"access_token":"a","refresh_token":"r"}}')

    leases = _providers.claim_host_signins(wrapper, "openshell-owner", 60)

    assert [lease.provider for lease in leases] == ["codex"]
    assert leases[0].sign_in_id == sign_in_id
    assert leases[0].sign_in_name == "Work"
    assert leases[0].files["auth.json"].startswith(b"{")
    assert _providers.claim_host_signins(wrapper, "another-owner", 60) == []
    leases[0].release()
    assert [lease.sign_in_id for lease in _providers.claim_host_signins(wrapper, "another-owner", 60)] == [sign_in_id]


def test_claim_leaves_a_provider_manual_when_no_sign_in_is_ready(tmp_path):
    wrapper, _ = _host_store(tmp_path)
    assert _providers.claim_host_signins(wrapper, "owner", 60) == []


def test_preview_reports_host_attachments_without_reserving(tmp_path):
    wrapper, store = _host_store(tmp_path)
    _publish(store, "claude", "Ops", b'{"token":"a","refreshToken":"r"}')
    env = {"ANTIGRAVITY_TOKENS": json.dumps([{"name": "One"}, {"name": "Two"}])}

    preview = _providers.preview(wrapper, env)

    assert preview["antigravity"] == {"attachment": "host-accounts", "accounts": 2}
    assert preview["opencode"] == {"attachment": "manual"}
    assert preview["claude"] == {"attachment": "host-sign-in", "name": "Ops"}
    assert preview["codex"] == {"attachment": "manual"}
    assert store.list()[0]["busy"] is False


def test_stage_signins_writes_credentials_and_plan_files_then_releases_the_startup(monkeypatch):
    calls: list[tuple[str, str | None]] = []

    def fake_run(device, command, *, client=None, timeout=120, stdin=None):
        calls.append((command, stdin))
        return {"output": ""}

    monkeypatch.setattr("sandbox.openshell._providers._transport.run", fake_run)
    lease = SimpleNamespace(
        provider="codex",
        sign_in_id="sign-in-1",
        sign_in_name="Work",
        files={"auth.json": b'{"tokens":{}}'},
    )
    plan = _providers.ProviderPlan(
        env={},
        attachments={"codex": "host-sign-in"},
        plan={"files": {".config/opencode/opencode.json": base64.b64encode(b'{"provider":{}}').decode()}},
        leases=[lease],
    )

    _providers.stage_signins(_device(), "box-1", plan)

    credential = next(call for call in calls if "/.codex-profile/auth.json" in call[0])
    assert "base64 -d" in credential[0]
    assert credential[1] == base64.b64encode(b'{"tokens":{}}').decode()
    agent_file = next(call for call in calls if ".config/opencode/opencode.json" in call[0])
    assert agent_file[1] == base64.b64encode(b'{"provider":{}}').decode()
    assert any("factory-providers-ready" in command for command, _ in calls)


def test_stage_signins_rejects_plan_files_that_escape_the_home():
    plan = _providers.ProviderPlan(
        env={},
        attachments={},
        plan={"files": {"../escape": base64.b64encode(b"x").decode()}},
        leases=[],
    )

    with pytest.raises(ValueError, match="under the sandbox home"):
        _providers.stage_signins(_device(), "box-1", plan)


def test_save_signins_rotates_and_releases(monkeypatch):
    rotated = b'{"tokens":{"access_token":"new","refresh_token":"new-r"}}'
    monkeypatch.setattr(
        "sandbox.openshell._providers._transport.run",
        lambda *args, **kwargs: {"output": base64.b64encode(rotated).decode()},
    )
    saved: list[dict[str, bytes]] = []
    released: list[bool] = []
    lease = SimpleNamespace(
        provider="codex",
        sign_in_id="sign-in-1",
        sign_in_name="Work",
        files={"auth.json": b"old"},
        save=lambda files: saved.append(files),
        release=lambda: released.append(True),
        hold=lambda: None,
    )

    result = _providers.save_signins(_device(), "box-1", [lease])

    assert result == {"saved": ["codex"], "held": []}
    assert saved == [{"auth.json": rotated}]
    assert released == [True]


def test_save_signins_keeps_a_lease_reserved_when_the_read_fails(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("device offline")

    monkeypatch.setattr("sandbox.openshell._providers._transport.run", fail)
    held: list[bool] = []
    lease = SimpleNamespace(
        provider="claude",
        sign_in_id="sign-in-2",
        sign_in_name="Ops",
        files={".credentials.json": b"old"},
        save=lambda files: None,
        release=lambda: None,
        hold=lambda: held.append(True),
    )

    result = _providers.save_signins(_device(), "box-1", [lease])

    assert result == {"saved": [], "held": ["claude"]}
    assert held == [True]
