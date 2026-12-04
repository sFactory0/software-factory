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
from sandbox._sandbox_startup import CLAUDE_MANAGED_MEMORY, sandbox_defaults
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from startup_support import inlined_startup

SANDBOXES = Path(__file__).resolve().parents[2]


def test_claude_managed_memory_documents_luna_default_and_haiku_fallback():
    instruction = sandbox_defaults()[CLAUDE_MANAGED_MEMORY]
    assert '{"providerInstanceId":"codex","model":"gpt-6-luna"' in instruction
    assert '"claudeAgent","model":"claude-haiku-5-5"' in instruction
    assert '"medium" for read-only lookups' in instruction
    assert "Needs decision" in instruction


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


def test_sync_and_hydrate_only_transcripts_in_attached_claude_config_dir(tmp_path, monkeypatch):
    profile_dir = tmp_path / "profile"
    transcripts = profile_dir / "projects" / "repo"
    transcripts.mkdir(parents=True)
    (transcripts / "session.jsonl").write_text('{"message":"hello"}\n')
    for name in (".credentials.json", ".claude.json"):
        (profile_dir / name).write_text("private-account-data")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(profile_dir))
    sync = T3UsageSync(storage_dir=tmp_path / "usage", userdata_dir=tmp_path / "userdata",
                       home_dir=tmp_path / "home")
    sync.ensure_storage_dirs()
    assert sync.sync()["transcripts"] == 1
    assert list(sync.storage_claude.rglob("*.jsonl"))
    assert not list(sync.storage_dir.rglob(".credentials.json"))
    assert not list(sync.storage_dir.rglob(".claude.json"))
    (transcripts / "session.jsonl").unlink()
    assert sync.hydrate()["transcripts"] == 1
    assert (transcripts / "session.jsonl").read_text() == '{"message":"hello"}\n'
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
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: [])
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
def test_launcher_defaults_claude_subagents_to_haiku_for_fresh_and_restored_sandboxes(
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
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: [])
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(),
                               load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {})
    launcher.launch(LaunchRequest(name="subagent-test",
                                  from_snapshot=from_snapshot))
    assert create.call_args.kwargs["env"]["CLAUDE_CODE_SUBAGENT_MODEL"] == "claude-haiku-5-5"
