"""A launch from a Filesystem Snapshot reinstalls the usage-sync tools and Provider Plan interpreter.

ADR 0156 (issues #382 and #381) refreshes the usage-sync tools so a snapshot captured before a layout
marker does not keep running an old sync. Issue #1130 also refreshes the Provider Plan interpreter so a
pre-fix snapshot applies the launch's Sign-in attachments and filters disabled Codex/Claude favorites."""

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from sandbox._sandbox_startup import (
    INSTALL_DEFAULTS,
    RESTORE_PROVIDER_PLAN_FILES,
    STARTUP_PAYLOAD_PREFIX,
    decode_startup_payload,
    encode_startup_payload,
    sandbox_startup_args,
)
from sandbox.agent_config._compiler import install_modal_context
from sandbox.agent_config._core import load_default
from sandbox.host_config import SandboxLimits, workstation_resources
from sandbox.skills import SkillsSnapshot, load_public_defaults, modal_startup_files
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
# Modal rejects total CMD argument bytes above 65,536, not only a single argument above Linux's 128 KiB.
MODAL_ARGV_LIMIT = 65536


def _argv_bytes(args: tuple[str, ...] | list[str]) -> int:
    return sum(len(arg.encode("utf-8")) + 1 for arg in args)


def _realistic_defaults() -> dict:
    """The fresh-launch worst case: current Shared Agent Skills plus Modal Workstation Context defaults."""
    request = SimpleNamespace(
        vm=True, from_snapshot=None, no_cloudflare=False,
        modal=True, react_native=False, sops=False, xfce=False,
    )
    context_defaults = install_modal_context(
        {}, load_default(), request=request, sandbox_name="argv-limit",
        repository="software-factory", has_github=True,
        effects_env={"ENABLE_T3": "1"}, has_t3=True, has_factory_host=True,
        resources=workstation_resources(SandboxLimits(cpu=6, memory_mib=24576), backend="modal"),
    )
    skills = modal_startup_files(SkillsSnapshot(
        repository="config", branch="main", head_sha="head", files=load_public_defaults(),
    ))
    return {**context_defaults, **skills}


def _moved(tmp_path: Path, files: dict, subdir: str) -> dict:
    return {str(tmp_path / subdir / name.lstrip("/")): value for name, value in files.items()}


def _assert_installed(moved: dict) -> None:
    for name, value in moved.items():
        text, mode = (value, 0o644) if isinstance(value, str) else value
        installed = Path(name)
        assert installed.read_text() == text
        assert installed.stat().st_mode & 0o777 == mode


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
    assert args[3].startswith(STARTUP_PAYLOAD_PREFIX) and args[7].startswith(STARTUP_PAYLOAD_PREFIX)
    restored = decode_startup_payload(args[3])
    plan = decode_startup_payload(args[7])
    fresh_args = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, defaults={"/etc/x": "x"})
    assert fresh_args[3].startswith(STARTUP_PAYLOAD_PREFIX)
    fresh = decode_startup_payload(fresh_args[3])
    assert set(restored) == USAGE_FILES | {"/etc/x"}
    assert set(plan) == PROVIDER_SETUP_FILES
    assert args[4] == "python3" and args[5] == "-c" and args[6] == RESTORE_PROVIDER_PLAN_FILES
    assert set(fresh) == {"/etc/x"}
    assert len(fresh_args) == 7


def test_startup_argv_stays_within_modal_limit_for_large_fresh_and_snapshot_payloads():
    # The removed Factory Test User skill file brought the current defaults below the raw limit (ADR 0259);
    # the fixture keeps this test on a payload larger than Modal's limit.
    fresh_defaults = {**_realistic_defaults(), "/etc/factory/argv-limit-fixture.txt": "x" * 8192}
    assert len(json.dumps(fresh_defaults, separators=(",", ":")).encode()) > MODAL_ARGV_LIMIT
    fresh = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, defaults=fresh_defaults)
    assert _argv_bytes(fresh) <= MODAL_ARGV_LIMIT
    assert decode_startup_payload(fresh[3]) == fresh_defaults

    context_defaults = {
        path: value for path, value in fresh_defaults.items()
        if not path.startswith("/root/.agents/skills/")
    }
    snapshot = sandbox_startup_args("main", REMOTE_STARTUP_SCRIPT, from_snapshot=True, defaults=context_defaults)
    assert _argv_bytes(snapshot) <= MODAL_ARGV_LIMIT
    assert len(json.dumps(restore_refresh_files(), separators=(",", ":")).encode()) > MODAL_ARGV_LIMIT
    assert decode_startup_payload(snapshot[7]) == restore_provider_plan_files()
    restored = decode_startup_payload(snapshot[3])
    assert set(restored) == set(context_defaults) | (set(restore_refresh_files()) - set(restore_provider_plan_files()))


def test_executed_startup_runners_install_encoded_files_with_modes(tmp_path):
    startup = tmp_path / "startup.sh"
    startup.write_text('printf "%s" "$1" > "$MARKER"\n')
    env = {"PATH": os.environ.get("PATH", "/bin:/usr/bin"), "MARKER": str(tmp_path / "fresh-started")}

    fresh_defaults = {
        **_realistic_defaults(),
        "/usr/local/bin/large-tool": ["#!/bin/sh\nexit 0\n", 0o755],
        "/etc/large-bare.txt": "bare text",
    }
    moved_fresh = _moved(tmp_path, fresh_defaults, "fresh")
    fresh_args = sandbox_startup_args("feature/fresh", str(startup), defaults=moved_fresh)
    result = subprocess.run(fresh_args, env=env, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "fresh-started").read_text() == "feature/fresh"
    _assert_installed(moved_fresh)

    snapshot = sandbox_startup_args(
        "feature/restore", str(startup), from_snapshot=True,
        defaults={path: value for path, value in fresh_defaults.items() if not path.startswith("/root/.agents/skills/")},
    )
    moved_files = _moved(tmp_path, decode_startup_payload(snapshot[3]), "snapshot")
    moved_plan = _moved(tmp_path, decode_startup_payload(snapshot[7]), "snapshot")
    args = list(snapshot)
    args[3] = encode_startup_payload(moved_files)
    args[7] = encode_startup_payload(moved_plan)
    scrub_root = tmp_path / "scrub-root"
    scrub_root.mkdir()
    args[2] = (
        args[2]
        .replace("['factory-provider-scrub', '/root']", f"['factory-provider-scrub', {str(scrub_root)!r}]")
        .replace("Path('/root/.factory-snapshot-scrubbed')", f"Path({str(tmp_path / 'scrubbed')!r})")
    )
    args[10] = args[10].replace("/root/.t3", str(tmp_path / "t3"))
    result = subprocess.run(
        args, env={"PATH": env["PATH"], "MARKER": str(tmp_path / "restore-started")},
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "restore-started").read_text() == "feature/restore"
    assert (tmp_path / "scrubbed").exists()
    _assert_installed(moved_files)
    _assert_installed(moved_plan)


def _install(tmp_path: Path, files: dict, command: str = "pass"):
    """Run the real installer with every path moved under `tmp_path`; `command` is Python the services stand in for."""
    moved = {str(tmp_path / name.lstrip("/")): value for name, value in files.items()}
    return subprocess.run(
        ["python3", "-c", INSTALL_DEFAULTS, encode_startup_payload(moved), "python3", "-c", command],
        capture_output=True, text=True, cwd=tmp_path,
    )


def test_provider_plan_refresh_writer_installs_both_files_atomically_and_stops_on_failure(tmp_path):
    files = restore_provider_plan_files()
    moved = {str(tmp_path / name.lstrip("/")): value for name, value in files.items()}
    result = subprocess.run(
        [sys.executable, "-c", RESTORE_PROVIDER_PLAN_FILES, encode_startup_payload(moved),
         sys.executable, "-c", "pass"],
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
        [sys.executable, "-c", RESTORE_PROVIDER_PLAN_FILES, encode_startup_payload(bad),
         sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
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


def test_installer_still_accepts_plain_json_from_agent_config_apply(tmp_path):
    target = tmp_path / "etc/plain.json"
    result = subprocess.run(
        [sys.executable, "-c", INSTALL_DEFAULTS, json.dumps({str(target): "plain"}),
         sys.executable, "-c", "pass"],
        capture_output=True, text=True, cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert target.read_text() == "plain"
    assert target.stat().st_mode & 0o777 == 0o644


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
