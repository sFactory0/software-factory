"""A launch from a Filesystem Snapshot reinstalls the usage-sync tools and Provider Plan interpreter.

ADR 0156 (issues #382 and #381) refreshes the usage-sync tools so a snapshot captured before a layout
marker does not keep running an old sync. Issue #1130 also refreshes the Provider Plan interpreter so a
pre-fix snapshot applies the launch's Sign-in attachments and filters disabled Codex/Claude favorites."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from sandbox._sandbox_startup import (
    INSTALL_DEFAULTS,
    RESTORE_PROVIDER_PLAN_FILES,
    sandbox_defaults,
    sandbox_startup_args,
)
from shared.image import (
    REMOTE_STARTUP_SCRIPT, REMOTE_T3_USAGE_COPY, REMOTE_T3_USAGE_LAYOUT, REMOTE_T3_USAGE_LAYOUT_STRICT,
    REMOTE_T3_USAGE_ROOTS, REMOTE_T3_USAGE_SLIM, REMOTE_T3_USAGE_SYNC,
    SHARED_DIR, restore_provider_plan_files, restore_refresh_files,
)

pytestmark = pytest.mark.slow_sandbox


USAGE_FILES = {
    REMOTE_T3_USAGE_SYNC, REMOTE_T3_USAGE_LAYOUT, REMOTE_T3_USAGE_LAYOUT_STRICT,
    REMOTE_T3_USAGE_SLIM, REMOTE_T3_USAGE_ROOTS, REMOTE_T3_USAGE_COPY,
}
PROVIDER_SETUP = "/usr/local/lib/factory/provider_setup.py"
PROVIDER_SETUP_FILES = {PROVIDER_SETUP, "/usr/local/lib/factory/provider_setup_files.py"}
# Linux refuses a single argv element above 128 KiB; the payload shares one element with the agent defaults.
MAX_ARG_STRLEN = 131072


def test_the_usage_sync_its_helpers_and_provider_setup_are_what_a_restore_reinstalls():
    files = restore_refresh_files()
    assert set(files) == USAGE_FILES | PROVIDER_SETUP_FILES
    for path, (text, mode) in files.items():
        assert text == (SHARED_DIR / f"{Path(path).stem.replace('-', '_')}.py").read_text()
        executable = path in (REMOTE_T3_USAGE_SYNC, PROVIDER_SETUP)
        assert mode == (0o755 if executable else 0o644)


def test_every_usage_module_is_refreshed_so_a_new_one_cannot_be_forgotten():
    modules = {path.stem for path in SHARED_DIR.glob("t3_usage_*.py")}
    refreshed = {Path(path).stem.replace("-", "_") for path in restore_refresh_files()}
    assert modules <= refreshed


def test_the_provider_plan_interpreter_and_helper_are_refreshed_for_pre_fix_snapshots():
    refreshed = {Path(path).stem.replace("-", "_") for path in restore_refresh_files()}
    assert {"provider_setup", "provider_setup_files"} <= refreshed


def test_only_a_snapshot_launch_carries_the_tools_in_two_payloads():
    args = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, from_snapshot=True, defaults={"/etc/x": "x"})
    restored = json.loads(args[3])
    plan = json.loads(args[7])
    fresh_args = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, defaults={"/etc/x": "x"})
    fresh = json.loads(fresh_args[3])
    assert set(restored) == USAGE_FILES | {"/etc/x"}
    assert set(plan) == PROVIDER_SETUP_FILES
    assert args[4] == "python3" and args[5] == "-c" and args[6] == RESTORE_PROVIDER_PLAN_FILES
    assert set(fresh) == {"/etc/x"}
    assert len(fresh_args) == 7


def test_each_snapshot_payload_stays_below_three_quarters_of_the_argument_limit():
    defaults = {**sandbox_defaults(), "/etc/factory/workstation.json": "x" * 6144}
    args = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, from_snapshot=True, defaults=defaults)
    for index in (3, 7):
        assert len(args[index].encode()) < MAX_ARG_STRLEN * 3 // 4


def _install(tmp_path: Path, files: dict, command: str = "pass"):
    """Run the real installer with every path moved under `tmp_path`; `command` is Python the services stand in for."""
    moved = {str(tmp_path / name.lstrip("/")): value for name, value in files.items()}
    return subprocess.run(
        ["python3", "-c", INSTALL_DEFAULTS, json.dumps(moved), "python3", "-c", command],
        capture_output=True, text=True, cwd=tmp_path,
    )


def test_provider_plan_refresh_writer_installs_both_files_atomically_and_stops_on_failure(tmp_path):
    files = restore_provider_plan_files()
    moved = {str(tmp_path / name.lstrip("/")): value for name, value in files.items()}
    result = subprocess.run(
        [sys.executable, "-c", RESTORE_PROVIDER_PLAN_FILES, json.dumps(moved), sys.executable, "-c", "pass"],
        capture_output=True, text=True, cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    for path, (text, mode) in moved.items():
        installed = Path(path)
        assert installed.read_text() == text
        assert installed.stat().st_mode & 0o777 == mode
    assert not list(tmp_path.rglob("*.tmp"))

    (tmp_path / "blocked").write_text("not a directory")
    marker = tmp_path / "started"
    bad = {str(tmp_path / "blocked" / "provider_setup.py"): ["x", 0o644]}
    failed = subprocess.run(
        [sys.executable, "-c", RESTORE_PROVIDER_PLAN_FILES, json.dumps(bad), sys.executable, "-c",
         f"open({str(marker)!r}, 'w').close()"],
        capture_output=True, text=True, cwd=tmp_path,
    )
    assert failed.returncode != 0
    assert not marker.exists()


def test_installer_replaces_a_stale_tool_atomically_and_keeps_it_executable(tmp_path):
    stale = tmp_path / "usr/local/bin/t3-usage-sync"
    stale.parent.mkdir(parents=True)
    stale.write_text("#!/usr/bin/env python3\n# stale build\n")
    stale.chmod(0o755)
    result = _install(tmp_path, {**restore_refresh_files(), "/etc/agent.txt": "bare text"})
    assert result.returncode == 0, result.stderr
    assert stale.read_text() == restore_refresh_files()[REMOTE_T3_USAGE_SYNC][0]
    assert os.access(stale, os.X_OK) and stale.stat().st_mode & 0o777 == 0o755
    assert (tmp_path / "usr/local/bin/t3_usage_layout.py").stat().st_mode & 0o777 == 0o644
    assert (tmp_path / "etc/agent.txt").stat().st_mode & 0o777 == 0o644  # bare text keeps today's mode
    assert not list(tmp_path.rglob("*.tmp"))


def test_a_failed_tool_write_prevents_service_start(tmp_path):
    (tmp_path / "usr").write_text("not a directory")
    marker = tmp_path / "started"
    result = _install(tmp_path, restore_refresh_files(), command=f"open({str(marker)!r}, 'w')")
    assert result.returncode != 0
    assert not marker.exists()


def test_installer_reconciles_opencode_credentials_from_the_launch_environment(tmp_path):
    target = tmp_path / "opencode.env"
    target.write_text("OPENCODE_GO_API_KEY=captured\nEXA_API_KEY=captured\n")
    base = {"PATH": os.environ.get("PATH", "/bin:/usr/bin"), "OPENCODE_ENV_PATH": str(target)}
    first = subprocess.run(
        [sys.executable, "-c", INSTALL_DEFAULTS, "{}", sys.executable, "-c", "pass"],
        capture_output=True, text=True,
        env={**base, "OPENCODE_GO_API_KEY": "current-go", "CONTEXT7_API_KEY": "current-context7"},
    )
    assert first.returncode == 0, first.stderr
    assert target.read_text() == "OPENCODE_GO_API_KEY=current-go\nCONTEXT7_API_KEY=current-context7\n"
    assert target.stat().st_mode & 0o777 == 0o600

    second = subprocess.run(
        [sys.executable, "-c", INSTALL_DEFAULTS, "{}", sys.executable, "-c", "pass"],
        capture_output=True, text=True, env=base,
    )
    assert second.returncode == 0, second.stderr
    assert not target.exists()


def test_the_reinstalled_tool_follows_the_marker_layout(tmp_path):
    """The installed copy, not a test import, runs against a marker volume holding old-layout inputs."""
    assert _install(tmp_path, restore_refresh_files()).returncode == 0
    tool = tmp_path / "usr/local/bin/t3-usage-sync"
    volume, userdata, home = tmp_path / "volume", tmp_path / "userdata", tmp_path / "home"
    volume.mkdir()
    (volume / ".usage-layout").write_text("records-1\n")
    userdata.mkdir()
    transcript = home / ".claude/projects/-work/session.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text('{"type": "user"}\n')
    rollout = home / ".codex/sessions/2026/12/04/rollout-1.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text("{}\n")
    env = {k: v for k, v in os.environ.items() if k not in {"CLAUDE_CONFIG_DIR", "T3_STORAGE_DIR"}}
    env["SANDBOX_NAME"] = "restored-sandbox"
    args = [sys.executable, str(tool), "--storage-dir", str(volume), "--userdata-dir", str(userdata), "--home-dir", str(home)]
    status = subprocess.run([*args, "status"], capture_output=True, text=True, env=env, check=True)
    assert "Layout:                  records-1" in status.stdout
    subprocess.run([*args, "sync"], capture_output=True, text=True, env=env, check=True)
    assert not (volume / "claude").exists() and not (volume / "codex").exists()
    assert sorted(path.name for path in volume.iterdir()) == [".usage-layout", "cache", "conversations", "opencode"]
