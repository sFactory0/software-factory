"""Agent system defaults are applied before fresh and restored sandbox services."""

import json
import os
from pathlib import Path
import subprocess
import tomllib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sandbox._launcher_secrets import LaunchSecrets
from sandbox._sandbox_startup import (
    CLAUDE_MANAGED_MEMORY, CODEX_SYSTEM_CONFIG, sandbox_defaults, sandbox_startup_args,
)
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from shared.image import REMOTE_STARTUP_SCRIPT, restore_refresh_files

pytestmark = pytest.mark.slow_sandbox


@pytest.mark.parametrize("from_snapshot", [False, True])
def test_launch_applies_defaults_before_startup_without_touching_profile_or_t3(tmp_path, from_snapshot):
    system_config = tmp_path / "etc/codex/config.toml"
    managed_memory = tmp_path / "etc/claude-code/CLAUDE.md"
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "config.toml").write_text('model = "gpt-6.1-sol"\n')
    (profile / "auth.json").write_text("saved credentials")
    t3 = tmp_path / "t3/userdata"
    t3.mkdir(parents=True)
    (t3 / "settings.json").write_text('{"custom": "T3 preferences"}')
    (t3 / "environment-id").write_text("cloned identity")
    startup = tmp_path / "legacy startup.sh"
    startup.write_text('cat "$SYSTEM_CONFIG"; printf "\\nbranch=%s\\n" "$1"\n')
    branch = 'feature/$(touch should-not-run)'
    args = list(sandbox_startup_args(branch, str(startup), from_snapshot=from_snapshot))
    payload = json.loads(args[3])
    refreshed = set(restore_refresh_files())
    # A snapshot launch also reinstalls the usage-sync tools; a fresh launch's image already has them.
    assert set(payload) & refreshed == (refreshed if from_snapshot else set())
    defaults = {path: text for path, text in payload.items() if path not in refreshed}
    assert set(defaults) == {
        CODEX_SYSTEM_CONFIG, CLAUDE_MANAGED_MEMORY, "/etc/claude-code/managed-settings.json",
        "/run/factory/t3-defaults.json", "/root/.config/opencode/opencode.json",
    }
    args[3] = json.dumps({
        str(system_config): defaults[CODEX_SYSTEM_CONFIG],
        str(managed_memory): defaults[CLAUDE_MANAGED_MEMORY],
        str(tmp_path / "managed-settings.json"): defaults["/etc/claude-code/managed-settings.json"],
        str(tmp_path / "t3-defaults.json"): defaults["/run/factory/t3-defaults.json"],
        str(tmp_path / "opencode.json"): defaults["/root/.config/opencode/opencode.json"],
    })
    if from_snapshot:
        # Exercise the actual snapshot reset without touching this host's T3 state.
        args[6] = args[6].replace("/root/.t3", str(t3.parent))
    env = {**os.environ, "CODEX_HOME": str(profile), "SYSTEM_CONFIG": str(system_config)}
    for _ in range(2):
        result = subprocess.run(args, env=env, cwd=tmp_path, capture_output=True, text=True, check=True)
        assert f"branch={branch}" in result.stdout
        assert "default_subagent_model" not in result.stdout
        config = tomllib.loads(system_config.read_text())
        assert "agents" not in config and "developer_instructions" not in config
        assert managed_memory.read_text() == defaults[CLAUDE_MANAGED_MEMORY]
        assert "inherits your model" in managed_memory.read_text()
    assert system_config.stat().st_mode & 0o777 == 0o644
    assert managed_memory.stat().st_mode & 0o777 == 0o644
    assert (profile / "config.toml").read_text() == 'model = "gpt-6.1-sol"\n'
    assert (profile / "auth.json").read_text() == "saved credentials"
    assert not (profile / "CLAUDE.md").exists() and not (profile / "AGENTS.md").exists()
    assert (t3 / "settings.json").read_text() == '{"custom": "T3 preferences"}'
    assert (t3 / "environment-id").exists() is not from_snapshot
    assert not (tmp_path / "should-not-run").exists()


def test_no_factory_subagent_model_or_forced_claude_setting_is_installed():
    defaults = sandbox_defaults()
    codex = tomllib.loads(defaults[CODEX_SYSTEM_CONFIG])
    assert "agents" not in codex and "developer_instructions" not in codex
    claude_text = defaults[CLAUDE_MANAGED_MEMORY]
    assert "No factory-wide Subagent Model default" in claude_text
    for removed in ("gpt-6-luna", "claude-haiku-5-5", "providerInstanceId"):
        assert removed not in claude_text
    assert json.loads(defaults["/etc/claude-code/managed-settings.json"]) == {"env": {}}


def test_automation_runtime_receives_managed_delegation_files_from_run_state():
    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "automation-runtime/Dockerfile").read_text()
    dockerignore = (root / "automation-runtime/Dockerfile.dockerignore").read_text()
    assert "COPY sandboxes/shared/claude-managed-memory.md" not in dockerfile
    assert "COPY sandboxes/shared/codex-config.toml" not in dockerfile
    assert "chmod 0644 /etc/claude-code/CLAUDE.md /etc/codex/config.toml" not in dockerfile
    assert "RUN mkdir -p /etc/codex /etc/claude-code" in dockerfile
    assert "!sandboxes/shared/claude-managed-memory.md" not in dockerignore
    assert "!sandboxes/shared/codex-config.toml" not in dockerignore
    assert [
        line for line in dockerignore.splitlines()
        if line.startswith("!sandboxes/shared/") and line != "!sandboxes/shared/repo_bootstrap.py"
    ] == []
    assert not (root / "automation-runtime/claude-managed-memory.md").exists()
    assert not (root / "automation-runtime/codex-config.toml").exists()
    assert not (root / "shared/claude-managed-memory.md").exists()
    assert not (root / "shared/codex-config.toml").exists()


@pytest.mark.parametrize("unwritable", ["codex", "claude"])
def test_failed_default_write_prevents_service_start(tmp_path, unwritable):
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("blocked")
    marker = tmp_path / "started"
    startup = tmp_path / "startup.sh"
    startup.write_text('touch "$MARKER"\n')
    args = list(sandbox_startup_args("main", str(startup)))
    good, bad = str(tmp_path / "etc/good.txt"), str(blocked / "config.toml")
    args[3] = json.dumps({bad: "x", good: "x"} if unwritable == "codex" else {good: "x", bad: "x"})
    result = subprocess.run(args, env={**os.environ, "MARKER": str(marker)}, capture_output=True)
    assert result.returncode != 0
    assert not marker.exists()


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
def test_launcher_provisions_agent_system_defaults_for_fresh_and_restored_sandboxes(
    tmp_path, monkeypatch, from_snapshot,
):
    sandbox = MagicMock(object_id="sb-codex-defaults")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, gh_org_name=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    if from_snapshot:
        monkeypatch.setattr(
            "sandbox.snapshots.get_snapshot",
            lambda image_id, **_kw: {
                "image_id": image_id,
                "launch_config": {
                    "vm": False, "memory": None, "modal": False, "sops": False,
                    "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                    "xfce": False, "xfce_port": 3000, "xfce_password": None,
                    "testing": False, "repo": None, "github_branch": None,
                },
            },
        )
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(),
                               load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {})
    launcher.launch(LaunchRequest(name="codex-defaults",
                                  from_snapshot=from_snapshot))
    args = create.call_args.args
    base_args = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, from_snapshot=bool(from_snapshot))
    assert args[:3] == base_args[:3]
    assert args[4:] == base_args[4:]
    expected = {
        "/etc/codex/config.toml", "/etc/claude-code/CLAUDE.md",
        "/etc/claude-code/managed-settings.json", "/run/factory/t3-defaults.json",
        "/root/.config/opencode/opencode.json", "/etc/factory/workstation.json",
        "/etc/factory/workstation.md",
    }
    if from_snapshot:
        expected |= set(restore_refresh_files())
    files = json.loads(args[3])
    assert set(files) == expected
    assert "Modal gVisor Sandbox" in files["/etc/claude-code/CLAUDE.md"]
    assert "Modal gVisor Sandbox" in files["/etc/factory/workstation.md"]
    assert "CODEX_HOME" not in create.call_args.kwargs["env"]
    assert "CLAUDE_CODE_SUBAGENT_MODEL" not in create.call_args.kwargs["env"]
