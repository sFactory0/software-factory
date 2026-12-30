"""OpenShell Provider attachments: Sign-in leases from the unified store, previews, and credential staging."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from sandbox import _launcher_secrets
from sandbox.openshell import _providers
from sandbox.openshell._errors import OpenShellError
from sandbox.openshell._launch_request import sign_in_selections
from sandbox.sign_ins import NONE
from sandbox.core import LaunchRequest
from sandbox.trusted_devices._models import DeviceRecord

pytestmark = pytest.mark.slow_sandbox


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


def test_acquire_leases_the_first_eligible_sign_in_and_records_each_provider(store, add_account):
    account_id, sign_in_id = add_account("codex", name="Work")

    leases = _acquire(store)

    lease = leases.primary("codex")
    assert (lease.sign_in_id, lease.sign_in_name, lease.sharing) == (sign_in_id, "Sign-in 1", "exclusive")
    assert lease.files["auth.json"].startswith(b"{")
    records = _providers.attachment_records(leases)
    assert [row["provider"] for row in records] == ["antigravity", "opencode", "claude", "codex"]
    assert records[-1] == {
        "provider": "codex", "sign_in_id": sign_in_id, "name": "Sign-in 1", "reason": None,
        "account_id": account_id, "account_name": "Work", "primary": True, "instance_id": "codex",
    }
    assert records[2] == {
        "provider": "claude", "sign_in_id": None, "name": None, "reason": "none_configured",
        "account_id": None, "account_name": None, "primary": False, "instance_id": None,
    }
    assert _providers.attachments_for(leases) == {
        "antigravity": "manual", "opencode": "manual", "codex": "host-sign-in", "claude": "manual",
    }
    leases.release_all()


def test_an_exclusive_sign_in_is_not_handed_to_a_second_launch(store, add_signed_in):
    add_signed_in("codex")
    first = _acquire(store)

    second = _acquire(store)

    assert second.primary("codex") is None
    assert second.reasons["codex"] == "all_in_use"
    assert _providers.attachment_records(second)[-1]["reason"] == "all_in_use"
    first.release_all()
    assert _acquire(store).primary("codex") is not None


def test_an_explicit_selection_is_honoured_and_a_missing_one_is_recorded(store, add_signed_in):
    add_signed_in("codex", identity="first@example.test", name="First")
    second_id = add_signed_in("codex", identity="second@example.test", name="Second")

    chosen = _acquire(store, {"codex": second_id})
    assert chosen.primary("codex").sign_in_id == second_id

    missing = _acquire(store, {"claude": "no-such-sign-in"})
    assert missing.reasons["claude"] == "not_found"


def test_explicit_none_skips_leasing_and_records_not_selected(store, add_signed_in):
    add_signed_in("codex")
    add_signed_in("antigravity", identity="google-subject-1", name="Shared")

    leases = _acquire(store, {"codex": NONE, "antigravity": NONE})

    assert leases.leases == {}
    assert leases.reasons["codex"] == "not_selected"
    assert leases.reasons["antigravity"] == "not_selected"
    assert "Codex Sign-in: none (not_selected)" in leases.lines()
    assert "Antigravity Sign-in: none (not_selected)" in leases.lines()
    records = {row["provider"]: row for row in _providers.attachment_records(leases)}
    assert (records["codex"]["sign_in_id"], records["codex"]["reason"]) == (None, "not_selected")
    assert (records["antigravity"]["sign_in_id"], records["antigravity"]["reason"]) == (None, "not_selected")
    assert _providers.attachments_for(leases)["codex"] == "manual"
    assert _providers.attachments_for(leases)["antigravity"] == "manual"


def test_selected_accounts_each_hold_a_lease_and_every_row_describes_them(store, add_account):
    first_account, first = add_account("codex", identity="first@example.test", name="Work")
    second_account, second = add_account("codex", identity="second@example.test", name="Home")

    leases = _acquire(store, {"codex": (first_account, second_account)})

    assert [lease.sign_in_id for lease in leases.leases["codex"]] == [first, second]
    rows = [row for row in _providers.attachment_records(leases) if row["provider"] == "codex"]
    assert [(row["sign_in_id"], row["primary"], row["instance_id"], row["account_name"]) for row in rows] == [
        (first, True, "codex", "Work"),
        (second, False, "codex-home", "Home"),
    ]
    assert _providers.attachments_for(leases)["codex"] == "host-sign-in"
    leases.release_all()


def test_sign_in_selections_read_the_request_and_refuse_unknown_providers():
    automatic = LaunchRequest(backend="openshell", backend_device="device-1")
    assert sign_in_selections(automatic) == {}

    chosen = SimpleNamespace(sign_ins={
        "codex": "automatic", "claude": " sign-in-2 ", "antigravity": " none ", "opencode": None,
    })
    assert sign_in_selections(chosen) == {
        "codex": None, "claude": "sign-in-2", "antigravity": NONE, "opencode": None,
    }

    with pytest.raises(OpenShellError, match="Unknown Provider"):
        sign_in_selections(SimpleNamespace(sign_ins={"gemini": "x"}))
    with pytest.raises(OpenShellError, match="Sign-in id, automatic, none"):
        sign_in_selections(SimpleNamespace(sign_ins={"codex": ""}))


def test_sign_in_selections_accept_account_lists_and_refuse_empty_or_repeated_ones():
    accounts = SimpleNamespace(sign_ins={"codex": ["account-1", "account-2"]})
    assert sign_in_selections(accounts) == {"codex": ("account-1", "account-2")}

    with pytest.raises(OpenShellError, match="at least one account"):
        sign_in_selections(SimpleNamespace(sign_ins={"codex": []}))
    with pytest.raises(OpenShellError, match="more than once"):
        sign_in_selections(SimpleNamespace(sign_ins={"codex": ["account-1", "account-1"]}))


def test_preview_reports_attachments_from_eligibility_and_leases_nothing(store, add_signed_in):
    add_signed_in("claude", name="Ops")
    add_signed_in("opencode", identity=None)

    preview = _providers.preview(store, {})

    assert preview["antigravity"] == {"attachment": "manual", "accounts": 0}
    assert preview["opencode"] == {"attachment": "host-key"}
    assert preview["claude"] == {"attachment": "host-sign-in", "name": "Sign-in 1"}
    assert preview["codex"] == {"attachment": "manual"}
    # A preview never reserves: the Sign-in is still leasable afterwards.
    assert _acquire(store).primary("claude") is not None


def test_shared_sign_ins_reach_the_launch_environment_and_legacy_values_are_dropped(store, add_signed_in, monkeypatch):
    add_signed_in("opencode", identity=None)
    leases = _acquire(store)
    monkeypatch.setattr(_launcher_secrets, "provider_env_from_leases",
                        lambda leased: {"OPENCODE_GO_API_KEY": "from-the-store"}, raising=False)

    env = _providers.launch_environment(
        {
            "OPENCODE_GO_API_KEY": "legacy-value", "ANTIGRAVITY_TOKENS": "[]", "EXA_API_KEY": "exa",
            "FACTORY_OPENCODE_ACCOUNTS": "legacy-accounts",
        },
        leases,
    )

    assert env == {"EXA_API_KEY": "exa", "OPENCODE_GO_API_KEY": "from-the-store"}
    leases.release_all()


def test_two_antigravity_accounts_reach_the_environment_as_one_token_list(store, add_account):
    def credentials(refresh: str) -> dict[str, bytes]:
        return {"credentials.json": json.dumps({
            "refresh_token": refresh, "client_id": "synthetic-client", "client_secret": "synthetic-secret",
        }).encode()}

    first, _ = add_account("antigravity", identity="work@example.test", name="Work", files=credentials("refresh-1"))
    second, _ = add_account("antigravity", identity="home@example.test", name="Home", files=credentials("refresh-2"))
    leases = _acquire(store, {"antigravity": (first, second)})

    env = _providers.launch_environment({"ANTIGRAVITY_TOKENS": "legacy"}, leases)

    tokens = json.loads(env["ANTIGRAVITY_TOKENS"])
    assert [(entry["instance_id"], entry["name"], entry["token"]) for entry in tokens] == [
        ("antigravity", "Work", "refresh-1"),
        ("antigravity-home", "Home", "refresh-2"),
    ]
    assert "FACTORY_OPENCODE_ACCOUNTS" not in env
    leases.release_all()


def test_a_second_opencode_account_is_named_in_factory_opencode_accounts(store, add_account):
    first, _ = add_account("opencode", identity=None, name="Work", files={"key": b"synthetic-key-work-0001"})
    second, _ = add_account("opencode", identity=None, name="Home", files={"key": b"synthetic-key-home-0002"})
    leases = _acquire(store, {"opencode": (first, second)})

    env = _providers.launch_environment({"FACTORY_OPENCODE_ACCOUNTS": "legacy"}, leases)

    assert env["OPENCODE_GO_API_KEY"] == "synthetic-key-work-0001"
    assert json.loads(env["FACTORY_OPENCODE_ACCOUNTS"]) == [
        {"instance_id": "opencode-home", "display_name": "Home", "key": "synthetic-key-home-0002"},
    ]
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
        accounts=[(0, lease)],
    )

    _providers.stage_signins(_device(), "box-1", plan)

    credential = next(call for call in calls if "/.codex-profile/auth.json" in call[0])
    assert "base64 -d" in credential[0]
    assert credential[1] == base64.b64encode(b'{"tokens":{}}').decode()
    agent_file = next(call for call in calls if ".config/opencode/opencode.json" in call[0])
    assert agent_file[1] == base64.b64encode(b'{"provider":{}}').decode()
    assert any("factory-providers-ready" in command for command, _ in calls)


def test_stage_signins_writes_each_account_into_its_own_home(monkeypatch):
    calls: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        "sandbox.openshell._providers._transport.run",
        lambda device, command, *, client=None, timeout=120, stdin=None: calls.append((command, stdin)) or {"output": ""},
    )
    first = SimpleNamespace(provider="codex", sharing="exclusive", files={"auth.json": b'{"first":true}'})
    second = SimpleNamespace(provider="codex", sharing="exclusive", files={"auth.json": b'{"second":true}'})
    plan = _providers.ProviderPlan(env={}, attachments={}, plan={}, accounts=[(0, first), (1, second)])

    _providers.stage_signins(_device(), "box-1", plan)

    primary = next(call for call in calls if "/.codex-profile/auth.json" in call[0] and "base64 -d" in call[0])
    extra = next(call for call in calls if "/.codex-profile-2/auth.json" in call[0] and "base64 -d" in call[0])
    assert primary[1] == base64.b64encode(b'{"first":true}').decode()
    assert extra[1] == base64.b64encode(b'{"second":true}').decode()


def test_stage_signins_writes_nothing_for_shared_sign_ins(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "sandbox.openshell._providers._transport.run",
        lambda device, command, **kwargs: calls.append(command) or {"output": ""},
    )
    shared = SimpleNamespace(provider="opencode", sign_in_id="o-1", sign_in_name="Go", sharing="shared",
                             files={"key": b"synthetic"})
    plan = _providers.ProviderPlan(env={}, attachments={}, plan={}, accounts=[(0, shared)])

    _providers.stage_signins(_device(), "box-1", plan)

    assert calls == []


def test_stage_signins_rejects_plan_files_that_escape_the_home():
    plan = _providers.ProviderPlan(
        env={},
        attachments={},
        plan={"files": {"../escape": base64.b64encode(b"x").decode()}},
        accounts=[],
    )

    with pytest.raises(ValueError, match="under the sandbox home"):
        _providers.stage_signins(_device(), "box-1", plan)


def test_blob_reader_reads_each_accounts_copy_from_its_own_home(monkeypatch):
    rotated = b'{"tokens":{"access_token":"new","refresh_token":"new-r"}}'
    commands: list[str] = []

    def fake_run(device, command, **kwargs):
        commands.append(command)
        return {"output": base64.b64encode(rotated).decode()}

    monkeypatch.setattr("sandbox.openshell._providers._transport.run", fake_run)

    read = _providers.blob_reader(_device(), "box-1")

    assert read("codex", "auth.json", 0) == rotated
    assert "/.codex-profile/auth.json" in commands[0]
    assert read("codex", "auth.json", 1) == rotated
    assert "/.codex-profile-2/auth.json" in commands[1]


def test_reattach_keeps_an_accounts_index_after_an_earlier_account_has_ended(store, add_account, signs):
    _, first = add_account("codex", identity="first@example.test", name="Work")
    _, second = add_account("codex", identity="second@example.test", name="Home")
    ref = "openshell-device-1-box-9"
    ended = signs.lease("codex", consumer_kind="openshell_sandbox", consumer_label="box-9",
                        selection=first, ttl_seconds=3600, external_ref=ref)
    signs.lease("codex", consumer_kind="openshell_sandbox", consumer_label="box-9",
                selection=second, ttl_seconds=3600, external_ref=ref)
    ended.release()
    record = SimpleNamespace(sandbox_id=ref, provider_leases=[
        {"provider": "codex", "sign_in_id": first, "name": "Sign-in 1", "reason": None},
        {"provider": "codex", "sign_in_id": second, "name": "Sign-in 1", "reason": None},
    ])

    rows = _providers.reattach(store, record, consumer_kind="openshell_sandbox")

    assert [(index, lease.sign_in_id) for index, lease in rows] == [(1, second)]
    for _, lease in rows:
        lease.release()
