"""Where each selected account lands: the primary at the provider home with its slot, every other account at its own home
with the same mount subpath and no environment variable; the report and the instance plan name each one."""

import modal

from sandbox.sign_in_volumes._layout import sandbox_tag
from sign_in_volumes_support import synthetic_files
import pytest

pytestmark = pytest.mark.slow_sandbox


def _account(h, provider: str, name: str, identity: str) -> tuple[str, str]:
    """A ready account of ``provider``. Returns (account id, Sign-in id)."""
    sign_in_id = h.sign_in(provider, identity, name=name)
    return h.account_of(sign_in_id), sign_in_id


def test_the_second_codex_account_mounts_at_its_own_home_with_the_same_subpath(h, launching):
    work, _ = _account(h, "codex", "Work", "work@example.test")
    personal, _ = _account(h, "codex", "Personal", "personal@example.test")
    with launching("sb-1", sign_ins={"codex": [work, personal]}) as launch:
        assert launch.env == {"CODEX_PROFILE": "A", "CODEX_HOME": "/root/.codex-profile"}  # no variable for extras
        assert set(launch.volumes) == {"/root/.codex-profile", "/root/.codex-profile-2"}
        primary, second = launch.volumes["/root/.codex-profile"], launch.volumes["/root/.codex-profile-2"]
        assert (primary.volume.name, primary.sub_path) == ("factory-codex-a", "/codex-home")
        assert (second.volume.name, second.sub_path) == ("factory-codex-c", "/codex-home")
        assert launch.tags[sandbox_tag("codex")] == "sb-1"


def test_the_second_claude_account_mounts_at_its_own_home(h, launching):
    work, _ = _account(h, "claude", "Work", "work@example.test")
    personal, _ = _account(h, "claude", "Personal", "personal@example.test")
    with launching("sb-1", sign_ins={"claude": [work, personal]}) as launch:
        assert launch.env == {"CLAUDE_PROFILE": "A", "CLAUDE_CONFIG_DIR": "/root/.claude-profile"}
        second = launch.volumes["/root/.claude-profile-2"]
        assert (second.volume.name, second.sub_path) == ("factory-claude-c", "/claude-home")


def test_the_report_lists_each_granted_account_primary_first_with_its_instance(h, launching):
    work, work_sign_in = _account(h, "codex", "Work", "work@example.test")
    personal, personal_sign_in = _account(h, "codex", "Personal", "personal@example.test")
    with launching("sb-1", sign_ins={"codex": [personal, work]}) as launch:
        rows = [row for row in launch.copies.report() if row["provider"] == "codex"]
    assert rows == [
        {"provider": "codex", "sign_in_id": work_sign_in, "name": "Sign-in 1", "reason": None, "account_id": work,
         "account_name": "Work", "primary": True, "instance_id": "codex"},
        {"provider": "codex", "sign_in_id": personal_sign_in, "name": "Sign-in 1", "reason": None,
         "account_id": personal, "account_name": "Personal", "primary": False, "instance_id": "codex-personal"},
    ]


def test_the_instance_plan_lists_each_later_account_with_its_instance_and_home(h, launching):
    work, _ = _account(h, "codex", "Work", "work@example.test")
    personal, _ = _account(h, "codex", "Personal", "personal@example.test")
    with launching("sb-1", sign_ins={"codex": [work, personal]}) as launch:
        assert launch.copies.instance_plan() == {"codex": [
            {"instance_id": "codex-personal", "display_name": "Personal", "home": "/root/.codex-profile-2"}]}


def test_a_single_account_per_provider_has_no_instance_plan(h, launching):
    _account(h, "codex", "Work", "work@example.test")
    with launching("sb-1") as launch:
        assert launch.copies.instance_plan() == {}


def test_a_later_shared_account_is_planned_with_its_instance_and_no_home(h, launching, monkeypatch):
    monkeypatch.setattr(modal.Secret, "from_dict", staticmethod(lambda values, **kwargs: object()))
    first = h.signs.create_account("antigravity", "Google")
    second = h.signs.create_account("antigravity", "Backup")
    h.signs.set_credentials(first["sign_ins"][0]["id"], synthetic_files("antigravity"), identity="subject-1")
    h.signs.set_credentials(second["sign_ins"][0]["id"], synthetic_files("antigravity"), identity="subject-2")
    with launching("sb-1", sign_ins={"antigravity": [first["id"], second["id"]]}) as launch:
        assert launch.copies.instance_plan() == {"antigravity": [
            {"instance_id": "antigravity-backup", "display_name": "Backup"}]}
        assert launch.volumes == {}  # shared accounts mount nothing
