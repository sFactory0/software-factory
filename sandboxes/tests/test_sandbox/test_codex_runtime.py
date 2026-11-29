"""Codex system defaults are applied before fresh and restored sandbox services."""

import os
from pathlib import Path
import subprocess
import tomllib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sandbox._sandbox_startup import CODEX_SYSTEM_CONFIG, sandbox_startup_args
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher


@pytest.mark.parametrize("from_snapshot", [False, True])
def test_launch_applies_defaults_before_startup_without_touching_profile_or_t3(tmp_path, from_snapshot):
    system_config = tmp_path / "etc/codex/config.toml"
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
    assert args[3] == CODEX_SYSTEM_CONFIG
    args[3] = str(system_config)
    if from_snapshot:
        # Exercise the actual snapshot reset without touching this host's T3 state.
        args[7] = args[7].replace("/root/.t3", str(t3.parent))
    env = {**os.environ, "CODEX_HOME": str(profile), "SYSTEM_CONFIG": str(system_config)}
    for _ in range(2):
        result = subprocess.run(args, env=env, cwd=tmp_path, capture_output=True, text=True, check=True)
        assert f"branch={branch}" in result.stdout
        assert 'default_subagent_model = "gpt-6-luna"' in result.stdout
        assert tomllib.loads(system_config.read_text())["agents"] == {
            "default_subagent_model": "gpt-6-luna",
            "default_subagent_reasoning_effort": "xhigh",
        }
    assert system_config.stat().st_mode & 0o777 == 0o644
    assert (profile / "config.toml").read_text() == 'model = "gpt-6.1-sol"\n'
    assert (profile / "auth.json").read_text() == "saved credentials"
    assert (t3 / "settings.json").read_text() == '{"custom": "T3 preferences"}'
    assert (t3 / "environment-id").exists() is not from_snapshot
    assert not (tmp_path / "should-not-run").exists()


def test_failed_config_write_prevents_service_start(tmp_path):
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("blocked")
    marker = tmp_path / "started"
    startup = tmp_path / "startup.sh"
    startup.write_text('touch "$MARKER"\n')
    args = list(sandbox_startup_args("main", str(startup)))
    args[3] = str(blocked / "config.toml")
    result = subprocess.run(args, env={**os.environ, "MARKER": str(marker)}, capture_output=True)
    assert result.returncode != 0
    assert not marker.exists()


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
def test_launcher_provisions_codex_system_defaults_for_fresh_and_restored_sandboxes(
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
                        SimpleNamespace(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _: [])
    monkeypatch.setattr("sandbox.launcher.prepare_profile", lambda *args: None)
    monkeypatch.setattr("sandbox.launcher.prepare_claude_profile", lambda *args: None)
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(),
                               load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {})
    launcher.launch(LaunchRequest(name="codex-defaults", t3=True, no_t3_persist=True,
                                  from_snapshot=from_snapshot))
    args = create.call_args.args
    assert args == sandbox_startup_args("main", "/root/startup.sh", from_snapshot=bool(from_snapshot))
    assert args[3] == "/etc/codex/config.toml"
    assert "CODEX_HOME" not in create.call_args.kwargs["env"]
    assert create.call_args.kwargs["env"]["CLAUDE_CODE_SUBAGENT_MODEL"] == "claude-haiku-5-5"
