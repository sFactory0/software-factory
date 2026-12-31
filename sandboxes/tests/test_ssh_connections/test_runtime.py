"""In-sandbox SSH Connections runtime tests against real temporary files and sshd."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys

import pytest

from sandbox.ssh_connections._paths import DROP_IN_CONTENT
from sandbox.ssh_connections._runtime import SSH_CONNECTIONS_RUNTIME
from sandbox.ssh_connections._runtime_accounts import ACCOUNT_HELPERS
from sandbox.ssh_connections._runtime_sshd import SSHD_HELPERS
from sandbox.ssh_connections._scrub import SSH_CONNECTIONS_SCRUB
from test_ssh_connections.support import (
    SandboxHarness,
    assert_no_pids_left,
    cleanup_process,
    spawn_sshd_session,
    start_sighup_target,
)

pytestmark = pytest.mark.slow_sandbox


def _run_runtime(harness: SandboxHarness, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", SSH_CONNECTIONS_RUNTIME, *args],
        env=env or harness.env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _effective_sshd_values(sshd: str, config: Path, user: str) -> dict[str, str]:
    result = subprocess.run(
        [sshd, "-T", "-C", f"user={user}", "-f", str(config)],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    values: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if " " in line:
            key, value = line.split(" ", 1)
            values[key] = value
    return values


def test_runtime_source_forbids_destructive_account_or_process_commands():
    assert "pkill" not in SSH_CONNECTIONS_RUNTIME
    assert "userdel" not in SSH_CONNECTIONS_RUNTIME
    assert "useradd" not in SSH_CONNECTIONS_RUNTIME
    assert "0o600" in SSH_CONNECTIONS_RUNTIME
    assert DROP_IN_CONTENT.endswith("Match all\n")
    assert "Match User sf-*\n" in DROP_IN_CONTENT
    assert "PasswordAuthentication yes" in DROP_IN_CONTENT
    assert "PermitRootLogin yes" in DROP_IN_CONTENT
    assert "KbdInteractiveAuthentication no" in DROP_IN_CONTENT


def test_create_persists_root_only_record_uid0_alias_and_reloads_sshd(tmp_path):
    harness = SandboxHarness(tmp_path)
    marker = tmp_path / "reload-marker"
    harness.start_reload_target(marker)
    try:
        result = _run_runtime(harness, "create")
        assert result.returncode == 0, result.stderr
        created = json.loads(result.stdout)
        assert re.fullmatch(r"sf-[0-9a-f]{8}", created["username"])
        assert re.fullmatch(r"[A-Za-z0-9_-]{32}", created["password"])
        assert marker.read_text(encoding="utf-8").count("hup\n") == 1

        store = harness.root / "etc/factory/ssh-connections.json"
        assert (store.stat().st_mode & 0o777) == 0o600
        assert json.loads(store.read_text(encoding="utf-8")) == [{
            "username": created["username"],
            "password": created["password"],
            "created_at": created["created_at"],
        }]
        assert f"{created['username']}:x:0:0::/root:/bin/bash\n" in (
            harness.root / "etc/passwd"
        ).read_text(encoding="utf-8")
        assert (harness.root / "etc/shadow").stat().st_mode & 0o777 == 0o600
        assert (harness.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").read_text(
            encoding="utf-8"
        ) == DROP_IN_CONTENT

        listed = _run_runtime(harness, "list")
        assert listed.returncode == 0
        assert json.loads(listed.stdout)["connections"][0]["username"] == created["username"]
    finally:
        harness.stop()


def test_real_sshd_evaluates_alias_password_access_without_enabling_root_password(tmp_path):
    sshd = shutil.which("sshd")
    if not sshd:
        pytest.skip("OpenSSH sshd binary is unavailable")
    harness = SandboxHarness(tmp_path)
    harness.start_reload_target()
    try:
        result = _run_runtime(harness, "create", env=harness.real_sshd_env())
        assert result.returncode == 0, result.stderr
        username = json.loads(result.stdout)["username"]
        config = harness.root / "etc/ssh/sshd_config"
        alias = _effective_sshd_values(sshd, config, username)
        root = _effective_sshd_values(sshd, config, "root")
        assert alias["permitrootlogin"] == "yes"
        assert alias["passwordauthentication"] == "yes"
        assert alias["kbdinteractiveauthentication"] == "no"
        assert root["permitrootlogin"] in ("prohibit-password", "without-password")
        assert root["passwordauthentication"] == "no"
    finally:
        harness.stop()


def test_delete_kills_only_exact_sshd_sessions_and_leaves_root_and_other_connections(tmp_path):
    harness = SandboxHarness(tmp_path)
    marker = tmp_path / "reload-marker"
    harness.start_reload_target(marker)
    sessions: list[subprocess.Popen] = []
    try:
        first = json.loads(_run_runtime(harness, "create").stdout)
        second = json.loads(_run_runtime(harness, "create").stdout)
        assert first["username"] != second["username"]
        sessions.append(spawn_sshd_session(f"sshd: {first['username']} [priv]"))
        sessions.append(spawn_sshd_session(f"sshd: {second['username']} [priv]"))
        sessions.append(spawn_sshd_session("sshd: root [priv]"))

        deleted = _run_runtime(harness, "delete", first["username"])
        assert deleted.returncode == 0, deleted.stderr
        assert json.loads(deleted.stdout)["killed_sessions"] == 1
        assert sessions[0].wait(timeout=5) == -signal.SIGTERM
        assert sessions[1].poll() is None
        assert sessions[2].poll() is None

        passwd = (harness.root / "etc/passwd").read_text(encoding="utf-8")
        shadow = (harness.root / "etc/shadow").read_text(encoding="utf-8")
        assert "root:x:0:0:root:/root:/bin/bash\n" in passwd
        assert first["username"] not in passwd and first["username"] not in shadow
        assert f"{second['username']}:x:0:0::/root:/bin/bash\n" in passwd
        assert (harness.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").is_file()
        assert len(json.loads((harness.root / "etc/factory/ssh-connections.json").read_text())) == 1
        assert marker.read_text(encoding="utf-8").count("hup\n") == 3

        last = _run_runtime(harness, "delete", second["username"])
        assert last.returncode == 0, last.stderr
        assert sessions[1].wait(timeout=5) == -signal.SIGTERM
        assert sessions[2].poll() is None
        assert "root:x:0:0:root:/root:/bin/bash\n" in (harness.root / "etc/passwd").read_text(encoding="utf-8")
        assert not (harness.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").exists()
        assert json.loads((harness.root / "etc/factory/ssh-connections.json").read_text()) == []
        assert marker.read_text(encoding="utf-8").count("hup\n") == 4
    finally:
        assert_no_pids_left(sessions)
        harness.stop()


def test_sshd_validation_failure_rolls_back_create_and_delete(tmp_path):
    harness = SandboxHarness(tmp_path)
    harness.start_reload_target()
    try:
        initial = json.loads(_run_runtime(harness, "create").stdout)
        store = harness.root / "etc/factory/ssh-connections.json"
        passwd = harness.root / "etc/passwd"
        shadow = harness.root / "etc/shadow"
        drop_in = harness.root / "etc/ssh/sshd_config.d/00-sf-connections.conf"
        before = (store.read_bytes(), passwd.read_bytes(), shadow.read_bytes(), drop_in.read_bytes())

        harness.sshd_deny = True
        failed_create = _run_runtime(harness, "create")
        assert failed_create.returncode != 0
        assert "synthetic sshd validation failure" not in failed_create.stderr
        assert failed_create.stderr.strip() == "SSH connection operation failed"
        assert (store.read_bytes(), passwd.read_bytes(), shadow.read_bytes(), drop_in.read_bytes()) == before

        failed_delete = _run_runtime(harness, "delete", initial["username"])
        assert failed_delete.returncode != 0
        assert (store.read_bytes(), passwd.read_bytes(), shadow.read_bytes(), drop_in.read_bytes()) == before
    finally:
        harness.stop()


def test_delete_unknown_and_invalid_usernames_leave_state_intact(tmp_path):
    harness = SandboxHarness(tmp_path)
    harness.start_reload_target()
    try:
        created = json.loads(_run_runtime(harness, "create").stdout)
        before = (harness.root / "etc/factory/ssh-connections.json").read_bytes()
        unknown = _run_runtime(harness, "delete", "sf-deadbeef")
        assert unknown.returncode == 0
        assert json.loads(unknown.stdout) == {"ok": False, "error": "not_found"}
        invalid = _run_runtime(harness, "delete", "../root")
        assert invalid.returncode == 0
        assert json.loads(invalid.stdout) == {"ok": False, "error": "invalid_username"}
        assert (harness.root / "etc/factory/ssh-connections.json").read_bytes() == before
        assert created["username"] in (harness.root / "etc/passwd").read_text(encoding="utf-8")
    finally:
        harness.stop()


def _snapshot_artifacts(harness: SandboxHarness) -> tuple[bytes | None, ...]:
    return tuple(
        (path.read_bytes() if path.is_file() else None)
        for path in (
            harness.root / "etc/factory/ssh-connections.json",
            harness.root / "etc/passwd",
            harness.root / "etc/shadow",
            harness.root / "etc/ssh/sshd_config.d/00-sf-connections.conf",
        )
    )


def test_reload_accepts_real_openssh_listener_proctitle_and_sighups(tmp_path):
    """Exercise the root='/' reload branch with the exact Ubuntu 24.04 OpenSSH 9.6p1 proctitle."""
    marker = tmp_path / "hup-marker"
    child = start_sighup_target(marker)
    proc_root = tmp_path / "proc"
    pid_dir = proc_root / str(child.pid)
    pid_dir.mkdir(parents=True)
    (pid_dir / "cmdline").write_bytes(
        b"sshd: /usr/sbin/sshd [listener] 0 of 10-100 startups\0"
    )
    (tmp_path / "bin").mkdir()
    fake_exe = tmp_path / "bin/sshd"
    fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
    (pid_dir / "exe").symlink_to(fake_exe)
    pid_file = tmp_path / "run/sshd.pid"
    pid_file.parent.mkdir()
    pid_file.write_text(f"{child.pid}\n", encoding="utf-8")

    script = "\n\n".join((ACCOUNT_HELPERS, SSHD_HELPERS)) + """
class _RootSlash:
    # str(root) == '/' takes the production /proc validation branch while keeping
    # the pid file inside a temporary directory.
    def __str__(self):
        return '/'
    def __truediv__(self, other):
        return Path(PID_FILE) if str(other) == 'run/sshd.pid' else Path('/') / other

assert _is_sshd_master(Path(PROC_ROOT), PID), 'listener proctitle/exe must be accepted'
assert reload_sshd(_RootSlash()) is True, 'SIGHUP must be sent to the master PID'
""".replace("PID_FILE", repr(str(pid_file))).replace("PROC_ROOT", repr(str(proc_root))).replace("PID", repr(child.pid))
    try:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "SF_SSHD_PROC_ROOT": str(proc_root)},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert marker.read_text(encoding="utf-8").count("hup\n") == 1
    finally:
        cleanup_process(child)


def test_reload_rejects_non_sshd_master_in_root_branch(tmp_path):
    marker = tmp_path / "hup-marker"
    child = start_sighup_target(marker)
    proc_root = tmp_path / "proc"
    pid_dir = proc_root / str(child.pid)
    pid_dir.mkdir(parents=True)
    (pid_dir / "cmdline").write_bytes(b"/usr/bin/python3 -c sleep\0")
    (pid_dir / "exe").symlink_to(sys.executable)
    script = "\n\n".join((ACCOUNT_HELPERS, SSHD_HELPERS)) + """
assert _is_sshd_master(Path(PROC_ROOT), PID) is False
""".replace("PROC_ROOT", repr(str(proc_root))).replace("PID", repr(child.pid))
    try:
        completed = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=10, check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert not marker.exists()
    finally:
        cleanup_process(child)


def test_atomic_writes_restrict_temp_mode_at_creation(tmp_path):
    target = tmp_path / "etc/shadow"
    target.parent.mkdir(parents=True)
    target.write_text("root:!:0::0:99999:7:::\n", encoding="utf-8")
    target.chmod(0o600)
    script = (
        ACCOUNT_HELPERS
        + "\nimport json, stat\n"
        + "real_open = os.open\n"
        + "modes = []\n"
        + "def tracking_open(path, flags, mode=None, *args, **kwargs):\n"
        + "    fd = real_open(path, flags, mode, *args, **kwargs)\n"
        + "    modes.append((Path(path).name, stat.S_IMODE(os.fstat(fd).st_mode)))\n"
        + "    return fd\n"
        + "os.open = tracking_open\n"
        + f"_atomic_write(Path({str(target)!r}), 'synthetic-secret\\n', 0o600)\n"
        + "print(json.dumps(modes))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=10, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    modes = json.loads(completed.stdout.strip())
    assert len(modes) == 1
    assert modes[0][0].startswith("shadow.tmp.")
    assert modes[0][1] == 0o600
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert not list(target.parent.glob("shadow.tmp.*"))


def test_scrub_restricts_temp_mode_at_creation(tmp_path):
    root = tmp_path / "root"
    (root / "etc/shadow").parent.mkdir(parents=True)
    (root / "etc/shadow").write_text(
        "root:!:0::0:99999:7:::\nsf-12345678:$6$synth:0::0:99999:7:::\n", encoding="utf-8",
    )
    (root / "etc/shadow").chmod(0o600)
    script = (
        "import json, os, stat\n"
        "real_open = os.open\n"
        "modes = []\n"
        "def tracking_open(path, flags, mode=None, *args, **kwargs):\n"
        "    fd = real_open(path, flags, mode, *args, **kwargs)\n"
        "    modes.append((Path(path).name, stat.S_IMODE(os.fstat(fd).st_mode)))\n"
        "    return fd\n"
        "os.open = tracking_open\n"
        + SSH_CONNECTIONS_SCRUB
        + "\nprint(json.dumps(modes))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(root)], capture_output=True, text=True, timeout=10, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    modes = json.loads(completed.stdout.strip())
    shadow_modes = [mode for name, mode in modes if name.startswith("shadow.tmp.")]
    assert shadow_modes == [0o600]
    assert stat.S_IMODE((root / "etc/shadow").stat().st_mode) == 0o600
    assert not list((root / "etc").glob("shadow.tmp.*"))


def test_delete_validation_failure_kills_no_sessions_and_leaves_files_intact(tmp_path):
    harness = SandboxHarness(tmp_path)
    harness.start_reload_target()
    sessions: list[subprocess.Popen] = []
    try:
        created = json.loads(_run_runtime(harness, "create").stdout)
        sessions.append(spawn_sshd_session(f"sshd: {created['username']} [priv]"))
        before = _snapshot_artifacts(harness)

        harness.sshd_deny = True
        failed = _run_runtime(harness, "delete", created["username"])
        assert failed.returncode != 0
        assert sessions[0].poll() is None
        assert _snapshot_artifacts(harness) == before
    finally:
        assert_no_pids_left(sessions)
        harness.stop()


def test_reload_failure_rolls_back_create_and_delete_without_killing_sessions(tmp_path):
    harness = SandboxHarness(tmp_path)
    harness.start_reload_target()
    sessions: list[subprocess.Popen] = []
    try:
        before = _snapshot_artifacts(harness)
        (harness.root / "run/sshd.pid").unlink()
        failed_create = _run_runtime(harness, "create")
        assert failed_create.returncode != 0
        assert failed_create.stderr.strip() == "SSH connection operation failed"
        assert _snapshot_artifacts(harness) == before

        harness.stop()
        harness.start_reload_target()
        created = json.loads(_run_runtime(harness, "create").stdout)
        sessions.append(spawn_sshd_session(f"sshd: {created['username']} [priv]"))
        before_delete = _snapshot_artifacts(harness)
        (harness.root / "run/sshd.pid").unlink()

        failed_delete = _run_runtime(harness, "delete", created["username"])
        assert failed_delete.returncode == 0
        assert json.loads(failed_delete.stdout) == {"ok": False, "error": "reload_failed"}
        assert sessions[0].poll() is None
        assert _snapshot_artifacts(harness) == before_delete
    finally:
        assert_no_pids_left(sessions)
        harness.stop()
