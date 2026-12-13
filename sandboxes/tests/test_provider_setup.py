"""The shared Provider Plan interpreter: provider instances, Antigravity files, and OpenCode env."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from shared.provider_setup import apply_plan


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
    assert cache["models"][0]["slug"] == "gemini-4-hydrogen"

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
