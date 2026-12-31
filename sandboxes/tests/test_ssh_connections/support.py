"""Deterministic in-process Modal sandbox double that executes the real SSH Connections runtime."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from types import SimpleNamespace

from sandbox.ssh_connections._runtime import SSH_CONNECTIONS_RUNTIME

_SSH_STUB = """#!/bin/sh
if [ "$1" = "-t" ] && [ "$SF_SSHD_DENY" = "1" ]; then
  echo 'synthetic sshd validation failure' >&2
  exit 1
fi
exit 0
"""

_SLEEP_SCRIPT = "import time; time.sleep(60)"
_RELOAD_SCRIPT = (
    "import signal, time\n"
    "def on_hup(*args):\n"
    "    with open({marker!r}, 'a', encoding='utf-8') as handle:\n"
    "        handle.write('hup\\n')\n"
    "signal.signal(signal.SIGHUP, on_hup)\n"
    "time.sleep(60)\n"
)


class FakeProc:
    """Minimal Modal exec process surface."""

    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self.stdout = SimpleNamespace(read=lambda: self._stdout)
        self.stderr = SimpleNamespace(read=lambda: self._stderr)

    def wait(self) -> int:
        return self.returncode


class SandboxHarness:
    """Runs the embedded runtime against a real temporary filesystem tree and a scripted sshd."""

    def __init__(self, tmp_path: Path, object_id: str = "sb-ssh-1", port: int = 43210) -> None:
        self.tmp_path = tmp_path
        self.object_id = object_id
        self.port = port
        self.root = tmp_path / "sandbox-root"
        self.bin = tmp_path / "bin"
        self.bin.mkdir(parents=True, exist_ok=True)
        for relative in ("etc/factory", "etc/ssh/sshd_config.d", "run"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / "etc/passwd").write_text("root:x:0:0:root:/root:/bin/bash\n", encoding="utf-8")
        (self.root / "etc/shadow").write_text("root:!:0::0:99999:7:::\n", encoding="utf-8")
        (self.root / "etc/shadow").chmod(0o600)
        (self.root / "etc/ssh/sshd_config").write_text(
            f"Include {self.root}/etc/ssh/sshd_config.d/*.conf\n"
            "PermitRootLogin prohibit-password\nPasswordAuthentication no\n",
            encoding="utf-8",
        )
        sshd = self.bin / "sshd"
        sshd.write_text(_SSH_STUB, encoding="utf-8")
        sshd.chmod(0o755)
        self.exec_calls: list[tuple[str, ...]] = []
        self.fail_exec = False
        self.sshd_deny = False
        self.tunnel_url: str | None = f"tcp://ssh.example.modal.host:{port}"
        self.tunnel_socket: tuple[str, int] | None = ("ssh.example.modal.host", port)
        self.poll_result: int | None = None
        self._reload_target: subprocess.Popen | None = None

    @property
    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PATH"] = f"{self.bin}:{env.get('PATH', '/usr/bin:/bin')}"
        env["SF_SSH_CONNECTIONS_ROOT"] = str(self.root)
        if self.sshd_deny:
            env["SF_SSHD_DENY"] = "1"
        else:
            env.pop("SF_SSHD_DENY", None)
        return env

    def real_sshd_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["SF_SSH_CONNECTIONS_ROOT"] = str(self.root)
        env.pop("SF_SSHD_DENY", None)
        return env

    def start_reload_target(self, marker: Path | None = None) -> Path | None:
        """Create a process whose PID is in /run/sshd.pid so SIGHUP reload is observable."""
        if self._reload_target is not None:
            return marker
        script = _RELOAD_SCRIPT.format(marker=str(marker)) if marker is not None else _SLEEP_SCRIPT
        self._reload_target = subprocess.Popen([sys.executable, "-c", script])
        (self.root / "run/sshd.pid").write_text(f"{self._reload_target.pid}\n", encoding="utf-8")
        return marker

    def stop(self) -> None:
        if self._reload_target is not None:
            self._reload_target.terminate()
            self._reload_target.wait(timeout=5)
            self._reload_target = None

    def poll(self) -> int | None:
        return self.poll_result

    def tunnels(self, timeout: int = 2) -> dict[int, object]:
        tunnel = SimpleNamespace(url=self.tunnel_url, tcp_socket=self.tunnel_socket)
        return {22: tunnel}

    def exec(self, *args: str, **kwargs: object) -> FakeProc:
        self.exec_calls.append(args)
        if self.fail_exec:
            return FakeProc(1, "", "synthetic exec failure")
        if len(args) >= 3 and args[0] == "python3" and args[1] == "-c" and args[2] == SSH_CONNECTIONS_RUNTIME:
            result = subprocess.run(
                [sys.executable, "-c", args[2], *args[3:]],
                env=self.env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            return FakeProc(result.returncode, result.stdout, result.stderr)
        return FakeProc(0, "{}", "")


def start_sighup_target(marker: Path) -> subprocess.Popen:
    """Spawn a child that appends one line to marker when it receives SIGHUP."""
    return subprocess.Popen([sys.executable, "-c", _RELOAD_SCRIPT.format(marker=str(marker))])


def spawn_sshd_session(argv0: str) -> subprocess.Popen:
    """Spawn a child whose /proc/<pid>/cmdline starts with an OpenSSH-style session label."""
    return subprocess.Popen([argv0, "-c", _SLEEP_SCRIPT], executable=sys.executable)


def cleanup_process(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
    proc.wait(timeout=5)


def assert_no_pids_left(procs: list[subprocess.Popen]) -> None:
    for proc in procs:
        cleanup_process(proc)


__all__ = [
    "FakeProc",
    "SandboxHarness",
    "SSH_CONNECTIONS_RUNTIME",
    "assert_no_pids_left",
    "cleanup_process",
    "signal",
    "spawn_sshd_session",
    "start_sighup_target",
]
