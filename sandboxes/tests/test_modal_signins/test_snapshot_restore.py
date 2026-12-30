"""Restoring a Modal snapshot strips copied Codex and Claude credential files before startup (ADR 0214)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from sandbox._sandbox_startup import RESTORE_INSTALL_DEFAULTS
from sandbox._t3_snapshot import RESET_CONNECT_IDENTITY, RESET_PROVIDER_CREDENTIALS, snapshot_startup_args
from sandbox.launch_options import SandboxLaunchConfiguration
from shared.image import LEGACY_REMOTE_STARTUP_SCRIPT, REMOTE_STARTUP_SCRIPT

pytestmark = pytest.mark.slow_sandbox


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_snapshot_restore_strips_primary_and_numbered_codex_and_claude_credentials_only(tmp_path):
    root = tmp_path / "root"
    kept = [
        root / ".codex-profile/config.toml",
        root / ".codex-profile/sessions/session.jsonl",
        root / ".codex-profile-2/config.toml",
        root / ".codex-profile-2/sessions/session.jsonl",
        root / ".claude-profile/projects/repo/session.jsonl",
        root / ".claude-profile/settings.json",
        root / ".claude-profile-2/projects/session.jsonl",
        root / ".claude/settings.json",
        root / ".codex-profile-other/auth.json",
    ]
    removed = [
        root / ".codex-profile/auth.json",
        root / ".codex-profile-2/auth.json",
        root / ".codex-profile-3/auth.json",
        root / ".codex/auth.json",
        root / ".claude-profile/.credentials.json",
        root / ".claude-profile/.claude.json",
        root / ".claude-profile-2/.credentials.json",
        root / ".claude-profile-2/.claude.json",
        root / ".claude/.credentials.json",
        root / ".claude/.claude.json",
        root / ".claude.json",
    ]
    for path in [*kept, *removed]:
        _write(path, "synthetic")

    subprocess.run([sys.executable, "-c", RESET_PROVIDER_CREDENTIALS, str(root)], check=True)

    assert all(not path.exists() for path in removed)
    assert all(path.read_text() == "synthetic" for path in kept)


def test_snapshot_startup_command_resets_identity_without_a_provider_rescrub(tmp_path):
    startup = tmp_path / "startup.sh"
    startup.write_text("#!/bin/bash\n")
    args = snapshot_startup_args("main", str(startup), str(startup))
    command = args[2]
    assert args[3] == "factory-snapshot-startup"
    assert args[4] == RESET_CONNECT_IDENTITY
    assert 'python3 -c "$1" /root/.t3' in command
    assert RESET_PROVIDER_CREDENTIALS not in args
    assert 'for candidate in "$2" "$3"' in command
    assert 'exec bash "$candidate" "$4"' in command
    assert args[-3:] == (str(startup), str(startup), "main")


def test_modal_startup_scrubs_snapshot_credentials_before_waiting_and_executing(tmp_path):
    root = tmp_path / "root"
    kept = root / ".codex-profile/config.toml"
    removed = root / ".codex-profile-2/auth.json"
    old_claude = root / ".claude-profile-3/.claude.json"
    for path in (kept, removed, old_claude):
        _write(path, "synthetic")
    marker = tmp_path / "ready"
    scrub_marker = tmp_path / "scrubbed"
    ran = tmp_path / "ran"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "FACTORY_PROVIDER_STAGE_TOKEN": "launch-token",
    }
    script = (
        RESTORE_INSTALL_DEFAULTS
        .replace("['factory-provider-scrub', '/root']", f"['factory-provider-scrub', {str(root)!r}]")
        .replace("Path('/root/.factory-snapshot-scrubbed')", f"Path({str(scrub_marker)!r})")
        .replace("Path('/root/.factory-providers-ready')", f"Path({str(marker)!r})")
    )
    argv = [sys.executable, "-c", script, "{}", sys.executable, "-c", f"open({str(ran)!r}, 'w').close()"]
    _write(marker, "stale-token\n")
    child = subprocess.Popen(argv, env=env)
    try:
        deadline = time.monotonic() + 5
        while not scrub_marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert scrub_marker.read_text() == "launch-token"
        assert not removed.exists() and not old_claude.exists()
        assert kept.read_text() == "synthetic"
        time.sleep(0.3)
        assert child.poll() is None and not ran.exists()
        _write(marker, "launch-token\n")
        assert child.wait(timeout=5) == 0
        assert ran.exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_non_destructive_snapshot_capture_leaves_the_source_sandbox_untouched(tmp_path, monkeypatch):
    from modal_signins_support import FakeSandbox, Harness
    from sandbox.apps._store import set_default_store
    from sandbox.snapshots import capture_sandbox_snapshot

    h = Harness(tmp_path)
    set_default_store(h.store)
    sandbox = FakeSandbox("sb-source")
    sandbox.files["/root/.codex-profile/auth.json"] = (b"source-credential", 0o600)
    sandbox.snapshot_filesystem = MagicMock(return_value=MagicMock(object_id="im-source"))
    from sandbox.modal_signins._providers import FILE_SCRIPT

    def exec_side_effect(*args, **kwargs):
        if len(args) > 2 and args[2] == FILE_SCRIPT:
            return FakeSandbox.exec(sandbox, *args, **kwargs)
        process = MagicMock()
        process.wait.return_value = 0 if args and args[0] == "sync" else 1
        process.stdout.read.return_value = ""
        process.stderr.read.return_value = ""
        return process

    sandbox.exec = exec_side_effect
    config = SandboxLaunchConfiguration(
        vm=False, memory=None, modal=False, sops=False, react_native=False, metro_port=8081,
        no_cloudflare=False, xfce=False, xfce_port=3000, xfce_password=None, testing=False,
        repo=None, github_branch=None,
    )
    monkeypatch.setattr("sandbox.snapshots._require_sandbox_launch_config", lambda *args, **kwargs: config)
    monkeypatch.setattr("sandbox.snapshots.record_snapshot", lambda **kwargs: {"name": "snap"})
    monkeypatch.setattr("modal.Sandbox.from_id", lambda sandbox_id, client=None: sandbox)
    monkeypatch.setattr("sandbox.profiles.get_active_profile_name", lambda: None)
    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda profile=None: MagicMock())
    monkeypatch.setattr("sandbox.profiles.has_own_client", lambda profile: False)

    result = capture_sandbox_snapshot("sb-source", terminate=False, launch_config=config, echo=False)

    assert result.terminated is False
    assert sandbox.terminate_calls == []
    assert sandbox.files["/root/.codex-profile/auth.json"] == (b"source-credential", 0o600)
    assert sandbox.files  # raw credentials stay in the source and in the snapshot image until deleted
