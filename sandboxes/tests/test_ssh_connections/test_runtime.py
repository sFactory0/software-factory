"""In-sandbox SSH Connections runtime tests against real temporary files and sshd."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys

import pytest

from sandbox.ssh_connections._paths import DROP_IN_CONTENT
from sandbox.ssh_connections._runtime import SSH_CONNECTIONS_RUNTIME
from test_ssh_connections.support import (
    SandboxHarness,
    assert_no_pids_left,
    spawn_sshd_session,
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
