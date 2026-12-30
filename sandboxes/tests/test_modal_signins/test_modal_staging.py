"""Modal Sign-ins are staged directly inside the sandbox at primary and numbered homes (ADR 0214)."""

from __future__ import annotations

from types import SimpleNamespace

import modal
import pytest

from sandbox.modal_signins import (
    PROVIDER_IDS,
    ModalSignIns,
    acquire,
    attachment_records,
    build_plan,
    stage_signins,
)
from sandbox.modal_signins._providers import SNAPSHOT_SCRUB_MARKER, read_blob
from sandbox.sign_ins import SelectedAccountUnavailable
from modal_signins_support import FakeSandbox, Harness

pytestmark = pytest.mark.slow_sandbox


def test_three_selected_codex_accounts_stage_at_primary_and_numbered_homes(tmp_path):
    h = Harness(tmp_path)
    accounts = [
        h.account_of(h.sign_in("codex", f"{name.lower()}@example.test", name))
        for name in ("Work", "Personal", "Third")
    ]

    leases = acquire(h.store, label="sb-1", selections={"codex": tuple(reversed(accounts))},
                     external_ref="sb-1", signs=h.signs)
    plan = build_plan(leases, stage_token="token-1")
    sandbox = FakeSandbox()

    staged = stage_signins(sandbox, plan.accounts, stage_token="token-1")

    assert staged == 3
    assert [path for path in sandbox.files if path.endswith("auth.json")] == [
        "/root/.codex-profile/auth.json",
        "/root/.codex-profile-2/auth.json",
        "/root/.codex-profile-3/auth.json",
    ]
    assert all(mode == 0o600 and content for content, mode in sandbox.files.values())
    assert sandbox.files["/root/.factory-providers-ready"] == (b"token-1", 0o600)
    assert plan.plan["accounts"] == {"codex": [
        {"instance_id": "codex-personal", "display_name": "Personal", "home": "/root/.codex-profile-2"},
        {"instance_id": "codex-third", "display_name": "Third", "home": "/root/.codex-profile-3"},
    ]}
    rows = attachment_records(leases)
    assert [row["provider"] for row in rows] == ["codex", "codex", "codex", "claude", "antigravity", "opencode"]
    assert [(row["account_name"], row["primary"], row["instance_id"]) for row in rows[:3]] == [
        ("Work", True, "codex"), ("Personal", False, "codex-personal"), ("Third", False, "codex-third"),
    ]
    assert all(row["sign_in_id"] is None and row["reason"] == "none_configured" for row in rows[3:])
    assert plan.env["CODEX_HOME"] == "/root/.codex-profile"
    assert plan.env["FACTORY_PROVIDER_STAGE"] == "1"
    assert plan.env["FACTORY_PROVIDER_STAGE_TOKEN"] == "token-1"
    assert plan.plan["providers"]["codex"]["enabled"] is True
    assert plan.plan["providers"]["codex"]["setup"] == "existing"
    assert plan.plan["providers"]["claude"]["enabled"] is False
    assert plan.plan["providers"]["claude"]["setup"] == "managed"
    h.assert_no_working_copy_table()


def test_claude_primary_and_extra_homes_stage_credentials_and_config(tmp_path):
    h = Harness(tmp_path)
    first = h.sign_in("claude", "a@example.test", "Work")
    second = h.sign_in("claude", "b@example.test", "Personal")
    third = h.sign_in("claude", "c@example.test", "Third")
    accounts = [h.account_of(first), h.account_of(second), h.account_of(third)]
    leases = acquire(h.store, label="sb-1", selections={"claude": tuple(accounts)},
                     external_ref="sb-1", signs=h.signs)
    plan = build_plan(leases)
    sandbox = FakeSandbox()

    stage_signins(sandbox, plan.accounts)

    for index, home in enumerate(("/root/.claude-profile", "/root/.claude-profile-2", "/root/.claude-profile-3")):
        for name in (".credentials.json", ".claude.json"):
            path = f"{home}/{name}"
            assert path in sandbox.files and sandbox.files[path][1] == 0o600
            assert read_blob(sandbox)("claude", name, index) == sandbox.files[path][0]
    assert plan.env["CLAUDE_CONFIG_DIR"] == "/root/.claude-profile"
    assert plan.plan["providers"]["claude"]["enabled"] is True
    assert plan.plan["providers"]["claude"]["setup"] == "existing"
    assert plan.plan["providers"]["codex"]["enabled"] is False
    assert plan.plan["providers"]["codex"]["setup"] == "managed"
    assert [entry["home"] for entry in plan.plan["accounts"]["claude"]] == [
        "/root/.claude-profile-2", "/root/.claude-profile-3",
    ]


def test_a_modal_launch_with_no_attached_sign_in_plans_codex_and_claude_disabled(tmp_path):
    h = Harness(tmp_path)
    leases = acquire(h.store, label="sb-empty", selections={}, external_ref="sb-empty", signs=h.signs)
    plan = build_plan(leases)

    for provider, driver in (("codex", "codex"), ("claude", "claudeAgent")):
        entry = plan.plan["providers"][provider]
        assert entry["driver"] == driver
        assert entry["enabled"] is False
        assert entry["setup"] == "managed"
        assert "home" not in entry
    assert "CODEX_HOME" not in plan.env and "CLAUDE_CONFIG_DIR" not in plan.env
    assert "accounts" not in plan.plan


def test_a_busy_codex_sign_in_also_plans_codex_disabled(tmp_path):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "busy@example.test", "Busy")
    h.lease("codex", sign_in_id, ref="other-sandbox")
    leases = acquire(h.store, label="sb-busy", selections={}, external_ref="sb-busy", signs=h.signs)
    plan = build_plan(leases)

    assert leases.primary("codex") is None
    assert plan.plan["providers"]["codex"]["enabled"] is False
    assert plan.plan["providers"]["claude"]["enabled"] is False


def test_shared_sign_ins_reach_a_modal_secret_and_never_a_volume_or_file(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    h.sign_in("codex", "a@example.test")
    h.sign_in("antigravity", "subject-1", "Google")
    secrets = []
    monkeypatch.setattr(
        modal.Secret, "from_dict", staticmethod(lambda values, **kwargs: secrets.append(values) or object())
    )

    leases = acquire(h.store, label="sb-1", selections={}, external_ref="sb-1", signs=h.signs)
    plan = build_plan(leases)
    sandbox = FakeSandbox()
    stage_signins(sandbox, plan.accounts)

    assert len(plan.secrets) == 1 and "ANTIGRAVITY_TOKENS" in secrets[0]
    assert "synthetic-antigravity" in secrets[0]["ANTIGRAVITY_TOKENS"]
    assert set(sandbox.files) == {"/root/.codex-profile/auth.json", "/root/.factory-providers-ready"}
    assert plan.env.get("ANTIGRAVITY_TOKENS") is None
    rows = attachment_records(leases)
    assert next(row for row in rows if row["provider"] == "antigravity")["instance_id"] == "antigravity"


def test_explicit_none_skips_leasing_and_logs_none_not_selected(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    h.sign_in("antigravity", "subject-1", "Google")
    secrets = []
    monkeypatch.setattr(
        modal.Secret, "from_dict", staticmethod(lambda values, **kwargs: secrets.append(values) or object())
    )
    logs: list[str] = []
    request = SimpleNamespace(profile=None, sign_ins={"antigravity": "none"}, from_snapshot=None)
    claims = ModalSignIns(
        {}, request, None, logs.append, sandbox_name="sb-none", app_name="repo",
        signs=h.signs, in_process=True,
    )

    claims.acquire()

    assert "Antigravity Sign-in: none (not_selected)" in logs
    row = next(item for item in claims.report() if item["provider"] == "antigravity")
    assert (row["sign_in_id"], row["reason"]) == (None, "not_selected")
    assert claims.plan.attachments["antigravity"] == "manual"
    assert claims.plan.secrets == [] and secrets == []
    assert h.lease_rows() == 0
    assert h.signs.eligibility("antigravity")[0]["eligible"] is True


def test_explicit_account_failure_rolls_back_every_lease(tmp_path):
    h = Harness(tmp_path)
    first = h.account_of(h.sign_in("codex", "a@example.test", "Work"))
    h.sign_in("codex", "b@example.test", "Personal")

    with pytest.raises(SelectedAccountUnavailable) as stopped:
        acquire(h.store, label="sb-2", selections={"codex": (first, "no-such-account")},
                external_ref="sb-2", signs=h.signs)
    assert stopped.value.reason == "not_found"
    assert h.lease_rows() == 0
    assert all(row["eligible"] for row in h.signs.eligibility("codex"))


def test_four_selected_codex_accounts_need_no_slot_cap_or_working_volume_table(tmp_path):
    h = Harness(tmp_path)
    accounts = [
        h.account_of(h.sign_in("codex", f"{name.lower()}@example.test", name))
        for name in ("One", "Two", "Three", "Four")
    ]
    leases = acquire(h.store, label="sb-many", selections={"codex": tuple(accounts)},
                     external_ref="sb-many", signs=h.signs)
    assert len(leases.all_leases()) == 4
    assert h.lease_rows() == 4
    h.assert_no_working_copy_table()


def test_a_restored_snapshot_waits_for_its_scrub_before_staging_fresh_credentials(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    account = h.account_of(h.sign_in("codex", "a@example.test", "Work"))
    request = SimpleNamespace(profile=None, sign_ins={"codex": [account]}, from_snapshot="im-source")
    claims = ModalSignIns(
        {}, request, None, lambda _: None, sandbox_name="sb-snapshot", app_name="repo",
        signs=h.signs, in_process=True,
    )
    claims.acquire()
    token = claims.plan.env["FACTORY_PROVIDER_STAGE_TOKEN"]
    sandbox = FakeSandbox("sb-snapshot")
    sandbox.files[SNAPSHOT_SCRUB_MARKER] = (b"stale-token", 0o600)
    sleeps = []

    def fake_sleep(_seconds):
        sleeps.append(True)
        assert "/root/.codex-profile/auth.json" not in sandbox.files
        sandbox.files[SNAPSHOT_SCRUB_MARKER] = (token.encode(), 0o600)

    monkeypatch.setattr("sandbox.modal_signins._providers.time.sleep", fake_sleep)

    claims.attach(sandbox)

    assert sleeps == [True]
    assert sandbox.files["/root/.codex-profile/auth.json"][1] == 0o600
    assert sandbox.files["/root/.factory-providers-ready"] == (token.encode(), 0o600)
