"""Claude runtime activation, SSH environment, and transcript isolation."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from shared.t3_usage_sync import T3UsageSync
from sandbox._launcher_secrets import LaunchSecrets
from sandbox._sandbox_startup import CLAUDE_MANAGED_MEMORY, sandbox_defaults
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from startup_support import inlined_startup

SANDBOXES = Path(__file__).resolve().parents[2]


def test_claude_managed_memory_states_that_subagents_inherit_the_caller_model():
    instruction = sandbox_defaults()[CLAUDE_MANAGED_MEMORY]
    assert "No factory-wide Subagent Model default" in instruction
    assert "inherits your model" in instruction
    assert "gpt-6-luna" not in instruction
    assert "claude-haiku-5-5" not in instruction
    assert "providerInstanceId" not in instruction


@pytest.mark.parametrize("script", ["shared/startup.sh", "scripts/setup.sh"])
@pytest.mark.parametrize("config_dir", [None, "/root/.claude-profile"])
def test_t3_enables_claude_and_preserves_existing_settings(script, config_dir, monkeypatch):
    content = (inlined_startup() if script == "shared/startup.sh" else SANDBOXES / script).read_text()
    block = content.split('if "claudeAgent" not in settings["providerInstances"]:', 1)[1]
    block = 'if "claudeAgent" not in settings["providerInstances"]:' + block.split(
        'if "codex" not in settings["providerInstances"]:', 1,
    )[0]
    monkeypatch.setenv("CLAUDE_RUNTIME_INSTALLED", "1")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    if config_dir:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", config_dir)
    settings = {"providerInstances": {"claudeAgent": {
        "driver": "claudeAgent", "enabled": False, "displayName": "My Claude",
        "homePath": "/root/.claude-profile",
    }}}
    exec(compile(block, script, "exec"), {"os": os, "settings": settings})
    provider = settings["providerInstances"]["claudeAgent"]
    assert provider["enabled"] is True
    assert provider["displayName"] == "My Claude"
    assert provider.get("homePath") == config_dir


def test_startup_keeps_status_token_private_and_exports_profile_to_ssh(tmp_path):
    content = inlined_startup().read_text()
    start = '    if [ -x /usr/local/bin/claudeprofile ]'
    block = start + content.split(start, 1)[1].split(
        '    # Allow Chrome headless shell', 1,
    )[0]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claudeprofile", "claude"):
        binary = bin_dir / name
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
    profile_dir = tmp_path / "profile with spaces"
    profile_dir.mkdir()
    shell_config = tmp_path / "claude-profile.sh"
    private_config = tmp_path / "claudeprofile.json"
    block = block.replace("/usr/local/bin/claudeprofile", str(bin_dir / "claudeprofile"))
    block = block.replace("/dev/shm/claudeprofile.json", str(private_config))
    block = block.replace("/etc/profile.d/claude-profile.sh", str(shell_config))
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path),
           "CLAUDE_PROFILE": "C", "CLAUDE_CONFIG_DIR": str(profile_dir),
           "CLAUDE_STATUS_URL": "https://factory.test/api/claude/profiles",
           "CLAUDE_STATUS_TOKEN": "private-status-token"}
    check = '\n[ -z "${CLAUDE_STATUS_TOKEN:-}" ] && [ -z "${CLAUDE_STATUS_URL:-}" ]'
    subprocess.run(["bash", "-eu", "-c", block + check], env=env, check=True)
    assert json.loads(private_config.read_text())["CLAUDE_STATUS_TOKEN"] == "private-status-token"
    assert private_config.stat().st_mode & 0o777 == 0o600
    assert profile_dir.stat().st_mode & 0o777 == 0o700
    assert "private-status-token" not in shell_config.read_text()
    ssh = subprocess.run(["bash", "-c", f'. "{shell_config}"; printf "%s" "$CLAUDE_CONFIG_DIR"'],
                         env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, check=True)
    assert ssh.stdout == str(profile_dir)


def test_usage_sync_never_copies_the_attached_claude_config_dir(tmp_path, monkeypatch):
    """Transcripts and account files of a Sign-in stay on its profile volume (ADR 0156)."""
    profile_dir = tmp_path / "profile"
    transcripts = profile_dir / "projects" / "repo"
    transcripts.mkdir(parents=True)
    (transcripts / "session.jsonl").write_text('{"message":"hello"}\n')
    for name in (".credentials.json", ".claude.json"):
        (profile_dir / name).write_text("private-account-data")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile_dir))
    storage = tmp_path / "usage"
    storage.mkdir()
    (storage / ".usage-layout").write_text("records-1\n")
    sync = T3UsageSync(storage_dir=storage, userdata_dir=tmp_path / "userdata", home_dir=tmp_path / "home")
    sync.sync()
    assert not (storage / "claude").exists()
    for name in (".credentials.json", ".claude.json", "session.jsonl"):
        assert not list(storage.rglob(name))
    (transcripts / "session.jsonl").unlink()
    sync.hydrate()
    assert not (transcripts / "session.jsonl").exists()
    assert not (tmp_path / "home" / ".claude").exists()


@pytest.mark.parametrize("selected", [True, False])
def test_t3_launcher_records_attached_claude_or_allows_manual_signin(tmp_path, monkeypatch, selected):
    sandbox = MagicMock(object_id="sb-claude")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    volume, bound = MagicMock(), []

    @contextmanager
    def claims(config, request, client, env, volumes, tags, log, *, enabled):
        if selected:
            env.update(CLAUDE_PROFILE="C", CLAUDE_CONFIG_DIR="/root/.claude-profile")
            volumes["/root/.claude-profile"] = volume
        yield SimpleNamespace(bind=bound.append, label=lambda provider: "C" if selected and provider == "claude" else None)

    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(), sandbox_claims_fn=claims,
                               load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {})
    running = launcher.launch(LaunchRequest(name="claude-test"))
    assert running.response.claude_profile == ("C" if selected else None)
    options = create.call_args.kwargs
    assert options["env"]["ENABLE_T3"] == "1"
    if selected:
        assert options["env"]["CLAUDE_CONFIG_DIR"] == "/root/.claude-profile"
        assert options["volumes"]["/root/.claude-profile"] == volume
    else:
        assert "CLAUDE_CONFIG_DIR" not in options["env"]
        assert "/root/.claude-profile" not in options["volumes"]
    assert bound == ["sb-claude"]


@pytest.mark.parametrize("from_snapshot", [None, "im-snapshot"])
def test_launcher_leaves_claude_subagent_model_unforced_for_fresh_and_restored_sandboxes(
    tmp_path, monkeypatch, from_snapshot,
):
    sandbox = MagicMock(object_id="sb-subagent")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw:
                        SimpleNamespace(gh_token=None, extra_env={}))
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
    launcher.launch(LaunchRequest(name="subagent-test",
                                  from_snapshot=from_snapshot))
    assert "CLAUDE_CODE_SUBAGENT_MODEL" not in create.call_args.kwargs["env"]
