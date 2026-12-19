"""Cross-kind lock grouping remains consistent across workers and recovery."""

import base64
from pathlib import Path
import struct
import subprocess
import time

import pytest

from sandbox import host_key
from sandbox._infra_helpers import VpsSshConfig, build_ssh_cmd
from sandbox.deployment_host import _locks
from sandbox.deployment_host._locks import remote_target_lock, target_group, target_lock
from sandbox.host_key import FACTORY_HOST_KNOWN_HOSTS, write_job_known_hosts

pytestmark = pytest.mark.slow_sandbox


HOST = "factory-host.test"


def _pin(port: int) -> str:
    name = b"ssh-ed25519"
    key = base64.b64encode(struct.pack(">I", len(name)) + name + struct.pack(">I", 32) + b"\x05" * 32).decode()
    return f"[{HOST}]:{port} ssh-ed25519 {key}\n"


def _deployment_values():
    return {
        "FACTORY_HOST_SSH_HOST": HOST,
        "FACTORY_HOST_SSH_PORT": "2222",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "private-key",
        FACTORY_HOST_KNOWN_HOSTS: _pin(2222),
    }


def _deployment_env(monkeypatch, tmp_path, values):
    known_hosts = write_job_known_hosts(values, tmp_path / "known_hosts")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_HOST", "1")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE", str(known_hosts))


def test_a_changed_host_key_is_not_reported_as_a_busy_target(monkeypatch, tmp_path):
    values = _deployment_values()
    _deployment_env(monkeypatch, tmp_path, values)
    changed = subprocess.CompletedProcess(
        [], 255, stdout="", stderr="@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\n"
    )
    monkeypatch.setattr(_locks.subprocess, "run", lambda *args, **kwargs: changed)
    with pytest.raises(host_key.HostKeyError) as raised:
        with remote_target_lock("dashboard", values):
            pass
    message = str(raised.value)
    assert "changed" in message and "modal-sandbox host pin" in message
    assert "busy" not in message


def test_a_non_key_ssh_failure_is_still_reported_as_busy(monkeypatch, tmp_path):
    values = _deployment_values()
    _deployment_env(monkeypatch, tmp_path, values)
    busy = subprocess.CompletedProcess([], 1, stdout="", stderr="flock: failed to get lock\n")
    monkeypatch.setattr(_locks.subprocess, "run", lambda *args, **kwargs: busy)
    with pytest.raises(RuntimeError, match="target is busy"):
        with remote_target_lock("resources", values):
            pass


def test_dashboard_and_resources_share_lock(tmp_path):
    with target_lock("dashboard", tmp_path, blocking=False):
        with pytest.raises(BlockingIOError):
            with target_lock("resources", tmp_path, blocking=False):
                pass


def test_docs_has_independent_lock(tmp_path):
    with target_lock("dashboard", tmp_path, blocking=False):
        with target_lock("docs", tmp_path, blocking=False):
            assert target_group("docs") == "docs"


def _remote_shell(command, lock_path, mode):
    cfg = VpsSshConfig(host="example.invalid", key_path=Path("/tmp/key"))
    return build_ssh_cmd(cfg, command)[-1]


def test_ssh_lock_wrapper_is_valid_shell_and_enforces_contention(tmp_path, monkeypatch):
    lock = tmp_path / "remote lock"
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK", "exclusive")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH", str(lock))
    command = _remote_shell("printf ready", lock, "exclusive")
    result = subprocess.run(["sh", "-c", command], capture_output=True, text=True)
    assert result.returncode == 0
    assert result.stdout == "ready"

    first = subprocess.Popen(["sh", "-c", _remote_shell("sleep 0.5", lock, "exclusive")])
    time.sleep(0.1)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK", "try")
    contender = subprocess.run(
        ["sh", "-c", _remote_shell("true", lock, "try")], capture_output=True, text=True
    )
    assert contender.returncode != 0
    first.wait(timeout=3)
    assert subprocess.run(["flock", "-n", str(lock), "true"], check=False).returncode == 0


def test_remote_lock_survives_ssh_parent_exit_while_child_runs(tmp_path, monkeypatch):
    lock = tmp_path / "remote.lock"
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK", "exclusive")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK_PATH", str(lock))
    owner = subprocess.Popen(["sh", "-c", _remote_shell("sleep 0.7 & wait", lock, "exclusive")])
    time.sleep(0.1)
    owner.kill()
    owner.wait(timeout=2)
    probe = subprocess.run(["flock", "-n", str(lock), "true"], check=False)
    assert probe.returncode != 0
    time.sleep(0.8)
    assert subprocess.run(["flock", "-n", str(lock), "true"], check=False).returncode == 0
