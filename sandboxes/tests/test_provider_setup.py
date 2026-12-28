"""The shared Provider Plan interpreter: provider instances, Antigravity files, and OpenCode env."""

from __future__ import annotations

import base64
import json
import stat
import subprocess
from pathlib import Path

import pytest

from shared.provider_setup import apply_plan

pytestmark = pytest.mark.slow_sandbox


def _plan(home: Path, **overrides):
    plan = {
        "home": str(home),
        "t3_base": str(home / ".t3"),
        "opencode_env": str(home / ".config/opencode/opencode.env"),
        "providers": {
            "antigravity": {"driver": "antigravity"},
            "opencode": {"driver": "opencode", "binary": str(home / ".opencode/bin/opencode")},
            "claude": {"driver": "claudeAgent", "home": str(home / ".claude-profile"), "enabled": True, "setup": "existing"},
            "codex": {"driver": "codex", "home": str(home / ".codex-profile"), "enabled": True, "setup": "existing"},
        },
    }
    plan.update(overrides)
    return plan


def _env(home: Path, **overrides):
    env = {
        "HOME": str(home),
        "ANTIGRAVITY_TOKENS": json.dumps([{"name": "Personal", "token": "refresh-token"}]),
        "ANTIGRAVITY_CLIENT_ID": "client-id",
        "ANTIGRAVITY_CLIENT_SECRET": "client-secret",
        "OPENCODE_GO_API_KEY": "opencode-key",
        "EXA_API_KEY": "exa-key",
        "CONTEXT7_API_KEY": "context7-key",
        "CLAUDE_RUNTIME_INSTALLED": "1",
        "CODEX_RUNTIME_INSTALLED": "1",
    }
    env.update(overrides)
    return env


def test_plan_writes_provider_instances_and_antigravity_files(tmp_path):
    settings = apply_plan(_plan(tmp_path), env=_env(tmp_path))

    instances = settings["providerInstances"]
    assert instances["antigravity"]["displayName"] == "Personal"
    assert instances["opencode"]["binaryPath"] == str(tmp_path / ".opencode/bin/opencode")
    assert instances["claudeAgent"] == {
        "driver": "claudeAgent", "enabled": True, "homePath": str(tmp_path / ".claude-profile"),
        "config": {"setupMode": "existing"}, "usageAccess": "allowed",
    }
    assert instances["codex"]["homePath"] == str(tmp_path / ".codex-profile")
    assert instances["codex"]["config"] == {"setupMode": "existing"}
    assert instances["codex"]["usageAccess"] == "allowed"

    acp = json.loads((tmp_path / ".gemini/antigravity-acp/acp_token.json").read_text())
    assert acp["refresh_token"] == "refresh-token"
    assert acp["client_id"] == "client-id"
    assert acp["token_uri"] == "https://oauth2.googleapis.com/token"
    cache = json.loads((tmp_path / ".t3/caches/antigravity.json").read_text())
    assert cache["auth"]["status"] == "authenticated"
    assert cache["models"][0]["slug"] == "gemini-helium"

    assert (tmp_path / ".config/opencode/opencode.env").read_text().splitlines() == [
        "OPENCODE_GO_API_KEY=opencode-key",
        "EXA_API_KEY=exa-key",
        "CONTEXT7_API_KEY=context7-key",
    ]


def test_plan_preserves_existing_settings_and_disables_a_missing_opencode_key(tmp_path):
    settings_path = tmp_path / ".t3/userdata/settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({
        "favorites": [{"provider": "codex", "model": "m"}],
        "providerInstances": {"custom": {"driver": "x"}, "opencode": {"driver": "opencode", "enabled": True}},
    }))
    env = _env(tmp_path)
    env.pop("OPENCODE_GO_API_KEY")
    settings = apply_plan(_plan(tmp_path), env=env)

    assert settings["favorites"] == [{"provider": "codex", "model": "m"}]
    assert settings["providerInstances"]["custom"] == {"driver": "x"}
    assert settings["providerInstances"]["opencode"]["enabled"] is False
    assert (tmp_path / ".config/opencode/opencode.env").read_text().splitlines() == [
        "EXA_API_KEY=exa-key",
        "CONTEXT7_API_KEY=context7-key",
    ]


def test_plan_enables_manual_codex_and_claude_without_credentials(tmp_path):
    env = _env(tmp_path)
    env.pop("CODEX_RUNTIME_INSTALLED")
    env.pop("CLAUDE_RUNTIME_INSTALLED")
    settings = apply_plan(_plan(tmp_path), env=env)

    assert settings["providerInstances"]["codex"]["enabled"] is False
    assert settings["providerInstances"]["claudeAgent"]["enabled"] is False
    assert settings["providerInstances"]["codex"]["config"] == {"setupMode": "existing"}


def test_plan_writes_agent_files_only_under_the_home(tmp_path):
    content = base64.b64encode(b'{"provider":{}}').decode()
    settings = apply_plan(
        _plan(tmp_path, files={".config/opencode/opencode.json": content}),
        env=_env(tmp_path),
    )

    assert settings["providerInstances"]["opencode"]["enabled"] is True
    assert (tmp_path / ".config/opencode/opencode.json").read_text() == '{"provider":{}}'


@pytest.mark.parametrize("name", ["../escape.json", "/etc/passwd", "a/../../b"])
def test_plan_rejects_files_outside_the_home(tmp_path, name):
    with pytest.raises(ValueError, match="under the sandbox home"):
        apply_plan(_plan(tmp_path, files={name: "eA=="}), env=_env(tmp_path))


def test_modal_plan_infers_claimed_homes_and_reads_t3_defaults(tmp_path):
    defaults = tmp_path / "t3-defaults.json"
    defaults.write_text(json.dumps({"defaultThreadEnvMode": "worktree", "favorites": [{"provider": "codex", "model": "m"}]}))
    env = {
        "HOME": str(tmp_path),
        "CODEX_RUNTIME_INSTALLED": "1",
        "CLAUDE_RUNTIME_INSTALLED": "1",
        "CODEX_HOME": str(tmp_path / "codex"),
        "CODEX_PROFILE": "A",
        "CLAUDE_CONFIG_DIR": str(tmp_path / "claude"),
        "CLAUDE_PROFILE": "C",
    }
    settings = apply_plan(
        {"home": str(tmp_path), "t3_base": str(tmp_path / ".t3"), "t3_defaults_path": str(defaults)},
        env=env,
    )

    assert settings["providerInstances"]["codex"]["homePath"] == str(tmp_path / "codex")
    assert settings["providerInstances"]["codex"]["config"] == {"setupMode": "existing"}
    assert settings["providerInstances"]["claudeAgent"]["config"] == {"setupMode": "existing"}
    assert settings["defaultThreadEnvMode"] == "worktree"
    assert settings["favorites"] == [{"provider": "codex", "model": "m"}]


def test_plan_merges_t3_defaults_without_overwriting_saved_values(tmp_path):
    settings_path = tmp_path / ".t3/userdata/settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({"defaultThreadEnvMode": "local"}))
    settings = apply_plan(
        _plan(tmp_path, t3_defaults={"defaultThreadEnvMode": "worktree", "favorites": [{"provider": "codex", "model": "m"}]}),
        env=_env(tmp_path),
    )

    assert settings["defaultThreadEnvMode"] == "local"
    assert settings["favorites"] == [{"provider": "codex", "model": "m"}]


def _extra_plan(home: Path) -> dict:
    """The plan of a launch with one extra codex, one extra claude and one extra OpenCode account (ADR 0214)."""
    return _plan(home, accounts={
        "codex": [{"instance_id": "codex-work", "display_name": "Work", "home": str(home / ".codex-profile-2")}],
        "claude": [{"instance_id": "claudeAgent-work", "display_name": "Work", "home": str(home / ".claude-profile-2")}],
        "opencode": [{"instance_id": "opencode-work", "display_name": "Work"}],
    })


def _extra_env(home: Path, accounts=None):
    """The same launch's environment: each extra OpenCode key arrives here, never in the plan."""
    if accounts is None:
        accounts = [{"instance_id": "opencode-work", "display_name": "Work", "key": "opencode-work-key"}]
    return _env(home, FACTORY_OPENCODE_ACCOUNTS=json.dumps(accounts))


def _fake_opencode(home: Path) -> None:
    """A stand-in primary OpenCode binary: it prints the key it was given and its arguments."""
    binary = home / ".opencode/bin/opencode"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text('#!/bin/sh\nprintf "%s|%s\\n" "$OPENCODE_GO_API_KEY" "$*"\n')
    binary.chmod(0o755)


def test_extra_codex_and_claude_accounts_get_their_own_provider_instances(tmp_path):
    settings = apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path))

    assert settings["providerInstances"]["codex-work"] == {
        "driver": "codex", "enabled": True, "displayName": "Work", "homePath": str(tmp_path / ".codex-profile-2"),
        "config": {"setupMode": "existing"}, "usageAccess": "allowed",
    }
    assert settings["providerInstances"]["claudeAgent-work"] == {
        "driver": "claudeAgent", "enabled": True, "displayName": "Work", "homePath": str(tmp_path / ".claude-profile-2"),
        "config": {"setupMode": "existing"}, "usageAccess": "allowed",
    }


def test_extra_accounts_leave_the_primary_instances_unchanged(tmp_path):
    _fake_opencode(tmp_path)
    instances = apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path))["providerInstances"]

    assert instances["codex"] == {
        "driver": "codex", "enabled": True, "homePath": str(tmp_path / ".codex-profile"),
        "config": {"setupMode": "existing"}, "usageAccess": "allowed",
    }
    assert instances["claudeAgent"]["homePath"] == str(tmp_path / ".claude-profile")
    assert instances["opencode"]["binaryPath"] == str(tmp_path / ".opencode/bin/opencode")
    assert (tmp_path / ".config/opencode/opencode.env").read_text().splitlines() == [
        "OPENCODE_GO_API_KEY=opencode-key",
        "EXA_API_KEY=exa-key",
        "CONTEXT7_API_KEY=context7-key",
    ]


def test_an_extra_opencode_account_gets_a_key_file_and_a_wrapper_that_holds_no_key(tmp_path):
    _fake_opencode(tmp_path)
    settings = apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path))

    accounts = tmp_path / ".config/opencode/accounts"
    key_file, wrapper = accounts / "opencode-work.env", accounts / "opencode-work.sh"
    assert key_file.read_text() == "OPENCODE_GO_API_KEY='opencode-work-key'\n"
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(wrapper.stat().st_mode) & stat.S_IXUSR
    assert "opencode-work-key" not in wrapper.read_text()
    assert settings["providerInstances"]["opencode-work"] == {
        "driver": "opencode", "enabled": True, "displayName": "Work", "binaryPath": str(wrapper), "usageAccess": "allowed",
    }
    run = subprocess.run([str(wrapper), "run", "a task"], capture_output=True, text=True, check=True)
    assert run.stdout == "opencode-work-key|run a task\n"


def test_an_opencode_key_with_quotes_and_shell_characters_reaches_the_binary_unchanged(tmp_path):
    _fake_opencode(tmp_path)
    key = "it's $HOME `id` \"quoted\" back\\slash"
    apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path, accounts=[
        {"instance_id": "opencode-work", "display_name": "Work", "key": key},
    ]))

    wrapper = tmp_path / ".config/opencode/accounts/opencode-work.sh"
    run = subprocess.run([str(wrapper)], capture_output=True, text=True, check=True)
    assert run.stdout == f"{key}|\n"


def test_an_extra_codex_account_is_disabled_when_the_codex_runtime_is_not_installed(tmp_path):
    env = _extra_env(tmp_path)
    env.pop("CODEX_RUNTIME_INSTALLED")
    settings = apply_plan(_extra_plan(tmp_path), env=env)

    assert settings["providerInstances"]["codex-work"]["enabled"] is False
    assert settings["providerInstances"]["claudeAgent-work"]["enabled"] is True


def test_a_plan_without_accounts_writes_no_extra_instance_or_account_file(tmp_path):
    _fake_opencode(tmp_path)
    settings = apply_plan(_plan(tmp_path), env=_extra_env(tmp_path))

    assert set(settings["providerInstances"]) == {"antigravity", "opencode", "claudeAgent", "codex"}
    assert not (tmp_path / ".config/opencode/accounts").exists()


def test_unsafe_keyless_or_multiline_extra_accounts_are_ignored(tmp_path):
    _fake_opencode(tmp_path)
    plan = _plan(tmp_path, accounts={
        "opencode": [
            {"instance_id": "../escape", "display_name": "Escape"},
            {"instance_id": "opencode-empty", "display_name": "Empty"},
            {"instance_id": "opencode-lines", "display_name": "Lines"},
        ],
        "codex": [
            {"instance_id": "codex/../x", "display_name": "X", "home": str(tmp_path / "x")},
            {"instance_id": "codex-nohome", "display_name": "NoHome"},
        ],
    })
    env = _extra_env(tmp_path, accounts=[
        {"instance_id": "../escape", "key": "escape-key"},
        {"instance_id": "opencode-lines", "key": "line-one\nline-two"},
    ])
    settings = apply_plan(plan, env=env)

    assert set(settings["providerInstances"]) == {"antigravity", "opencode", "claudeAgent", "codex"}
    assert not (tmp_path / ".config/opencode/escape.env").exists()
    assert not (tmp_path / ".config/opencode/accounts").exists()


# Every instance this plan writes, the primary ones and each extra account (ADR 0150 amendment, ADR 0214).
USAGE_INSTANCES = ("claudeAgent", "codex", "antigravity", "opencode", "claudeAgent-work", "codex-work", "opencode-work")


def test_every_instance_the_plan_writes_is_allowed_usage_access(tmp_path):
    instances = apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path))["providerInstances"]

    assert {name: instances[name].get("usageAccess") for name in USAGE_INSTANCES} == {name: "allowed" for name in USAGE_INSTANCES}


def test_a_denial_saved_in_t3_code_survives_a_later_plan(tmp_path):
    settings_path = tmp_path / ".t3/userdata/settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({"providerInstances": {name: {"usageAccess": "denied"} for name in USAGE_INSTANCES}}))
    instances = apply_plan(_extra_plan(tmp_path), env=_extra_env(tmp_path))["providerInstances"]

    assert {name: instances[name]["usageAccess"] for name in USAGE_INSTANCES} == {name: "denied" for name in USAGE_INSTANCES}
