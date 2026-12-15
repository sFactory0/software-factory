"""OpenShell Provider attachments: Sign-in leases from the unified store, previews, and credential staging."""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from sandbox import _launcher_secrets
from sandbox.openshell import _providers
from sandbox.openshell._errors import OpenShellError
from sandbox.openshell._launch_request import sign_in_selections
from sandbox.core import LaunchRequest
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


@pytest.fixture
def store(tmp_path):
    return SimpleNamespace(database=str(tmp_path / "factory.db"))


def _acquire(store, selections=None):
    return _providers.acquire(
        store, consumer_kind="openshell_sandbox", label="OpenShell sandbox test",
        selections=selections or {}, ttl_seconds=60,
    )


def test_acquire_leases_the_first_eligible_sign_in_and_records_each_provider(store, add_signed_in):
    sign_in_id = add_signed_in("codex", name="Work")

    leases = _acquire(store)

    lease = leases.leases["codex"]
    assert (lease.sign_in_id, lease.sign_in_name, lease.sharing) == (sign_in_id, "Sign-in 1", "exclusive")
    assert lease.files["auth.json"].startswith(b"{")
    records = _providers.attachment_records(leases)
    assert [row["provider"] for row in records] == ["antigravity", "opencode", "claude", "codex"]
    assert records[-1] == {"provider": "codex", "sign_in_id": sign_in_id, "name": "Sign-in 1", "reason": None}
    assert records[2] == {"provider": "claude", "sign_in_id": None, "name": None, "reason": "none_configured"}
    assert _providers.attachments_for(leases) == {
        "antigravity": "manual", "opencode": "manual", "codex": "host-sign-in", "claude": "manual",
    }
    leases.release_all()


def test_an_exclusive_sign_in_is_not_handed_to_a_second_launch(store, add_signed_in):
    add_signed_in("codex")
    first = _acquire(store)

    second = _acquire(store)

    assert "codex" not in second.leases
    assert second.reasons["codex"] == "all_in_use"
    assert _providers.attachment_records(second)[-1]["reason"] == "all_in_use"
    first.release_all()
    assert "codex" in _acquire(store).leases


def test_an_explicit_selection_is_honoured_and_a_missing_one_is_recorded(store, add_signed_in):
    add_signed_in("codex", identity="first@example.test", name="First")
    second_id = add_signed_in("codex", identity="second@example.test", name="Second")

    chosen = _acquire(store, {"codex": second_id})
    assert chosen.leases["codex"].sign_in_id == second_id

    missing = _acquire(store, {"claude": "no-such-sign-in"})
    assert missing.reasons["claude"] == "not_found"


def test_sign_in_selections_read_the_request_and_refuse_unknown_providers():
    automatic = LaunchRequest(backend="openshell", backend_device="device-1")
    assert sign_in_selections(automatic) == {}

    chosen = SimpleNamespace(sign_ins={"codex": "automatic", "claude": " sign-in-2 ", "opencode": None})
    assert sign_in_selections(chosen) == {"codex": None, "claude": "sign-in-2", "opencode": None}

    with pytest.raises(OpenShellError, match="does not use"):
        sign_in_selections(SimpleNamespace(sign_ins={"gemini": "x"}))
    with pytest.raises(OpenShellError, match="Sign-in id or automatic"):
        sign_in_selections(SimpleNamespace(sign_ins={"codex": ""}))


def test_preview_reports_attachments_from_eligibility_and_leases_nothing(store, add_signed_in):
    add_signed_in("claude", name="Ops")
    add_signed_in("opencode", identity=None)

    preview = _providers.preview(store, {})

    assert preview["antigravity"] == {"attachment": "manual", "accounts": 0}
    assert preview["opencode"] == {"attachment": "host-key"}
    assert preview["claude"] == {"attachment": "host-sign-in", "name": "Sign-in 1"}
    assert preview["codex"] == {"attachment": "manual"}
    # A preview never reserves: the Sign-in is still leasable afterwards.
    assert "claude" in _acquire(store).leases


def test_shared_sign_ins_reach_the_launch_environment_and_legacy_values_are_dropped(store, add_signed_in, monkeypatch):
    add_signed_in("opencode", identity=None)
    leases = _acquire(store)
    monkeypatch.setattr(_launcher_secrets, "provider_env_from_leases",
                        lambda leased: {"OPENCODE_GO_API_KEY": "from-the-store"}, raising=False)

    env = _providers.launch_environment(
        {"OPENCODE_GO_API_KEY": "legacy-value", "ANTIGRAVITY_TOKENS": "[]", "EXA_API_KEY": "exa"}, leases,
    )

    assert env == {"EXA_API_KEY": "exa", "OPENCODE_GO_API_KEY": "from-the-store"}
    leases.release_all()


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
        sharing="exclusive",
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


def test_stage_signins_writes_nothing_for_shared_sign_ins(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "sandbox.openshell._providers._transport.run",
        lambda device, command, **kwargs: calls.append(command) or {"output": ""},
    )
    shared = SimpleNamespace(provider="opencode", sign_in_id="o-1", sign_in_name="Go", sharing="shared",
                             files={"key": b"synthetic"})
    plan = _providers.ProviderPlan(env={}, attachments={}, plan={}, leases=[shared])

    _providers.stage_signins(_device(), "box-1", plan)

    assert calls == []


def test_stage_signins_rejects_plan_files_that_escape_the_home():
    plan = _providers.ProviderPlan(
        env={},
        attachments={},
        plan={"files": {"../escape": base64.b64encode(b"x").decode()}},
        leases=[],
    )

    with pytest.raises(ValueError, match="under the sandbox home"):
        _providers.stage_signins(_device(), "box-1", plan)


def test_blob_reader_reads_the_sandbox_copy_back_over_the_device(monkeypatch):
    rotated = b'{"tokens":{"access_token":"new","refresh_token":"new-r"}}'
    commands: list[str] = []

    def fake_run(device, command, **kwargs):
        commands.append(command)
        return {"output": base64.b64encode(rotated).decode()}

    monkeypatch.setattr("sandbox.openshell._providers._transport.run", fake_run)

    read = _providers.blob_reader(_device(), "box-1")

    assert read("codex", "auth.json") == rotated
    assert "/.codex-profile/auth.json" in commands[0]
