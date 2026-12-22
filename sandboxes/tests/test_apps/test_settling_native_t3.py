"""The settle command's T3 read and thread settle, against an isolated native T3 Code server (ADR 0129, ADR 0239)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from types import SimpleNamespace
import uuid

import pytest

from sandbox.apps._retire_fallback import read_shell
from sandbox.apps._thread_rpc import _DISPATCH_NODE_SCRIPT
from scripts.process_tree import stop_process_tree

NATIVE_T3 = "/opt/t3/t3" if Path("/opt/t3/t3").is_file() else shutil.which("t3")

pytestmark = pytest.mark.native_t3


class _LocalProcess:
    """The part of a sandbox process that exec_in_sandbox reads, run on this machine instead."""

    def __init__(self, cmd: tuple[str, ...], env: dict[str, str]) -> None:
        self._cmd, self._env, self._stdin = list(cmd), env, []
        self._result: subprocess.CompletedProcess | None = None
        self.stdin = SimpleNamespace(write=self._stdin.append, write_eof=lambda: None, drain=lambda: None)
        self.stdout = SimpleNamespace(read=lambda: self._result.stdout)
        self.stderr = SimpleNamespace(read=lambda: self._result.stderr)

    def wait(self) -> int:
        self._result = subprocess.run(self._cmd, input="".join(self._stdin), text=True, capture_output=True,
                                      env=self._env, timeout=90)
        return self._result.returncode


class _LocalSandbox:
    def __init__(self, env: dict[str, str]) -> None:
        self._env = env

    def exec(self, *cmd: str, timeout: int | None = None) -> _LocalProcess:
        return _LocalProcess(cmd, self._env)


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@pytest.fixture
def native_t3(tmp_path):
    """Starts one T3 Code server on a private data directory and yields its directory and environment."""
    base = tmp_path / "t3"
    (base / "userdata").mkdir(parents=True)
    (base / "userdata/settings.json").write_text(json.dumps({
        "providerInstances": {name: {"driver": name, "enabled": False, "binaryPath": "/bin/false"}
                              for name in ("codex", "claudeAgent")},
        "enableProviderUpdateChecks": False, "autoResumeLimitedThreads": False, "snoozeLimitedThreads": False,
    }))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "t3").symlink_to(NATIVE_T3)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    port = _free_port()
    with (tmp_path / "server.log").open("w") as log:
        process = subprocess.Popen([NATIVE_T3, "serve", "--base-dir", str(base), "--port", str(port), "--host", "127.0.0.1"],
                                   cwd=workspace, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 30
            while not (base / "userdata/server-runtime.json").exists():
                assert process.poll() is None, "Isolated T3 failed to start"
                assert time.monotonic() < deadline, "Isolated T3 startup timed out"
                time.sleep(0.1)
            subprocess.run([NATIVE_T3, "project", "add", "--base-dir", str(base), str(workspace)],
                           check=True, capture_output=True, text=True, timeout=60, env=env)
            yield base, env
        finally:
            stop_process_tree(process, grace=15)


def _threads(sandbox: _LocalSandbox, base: Path) -> list[dict]:
    return read_shell(sandbox, base_dir=str(base))["threads"]


def _dispatch(base: Path, env: dict[str, str], command: dict) -> None:
    payload = {"baseDir": str(base), "command": {"commandId": str(uuid.uuid4()), **command}}
    result = subprocess.run(["node", "-e", _DISPATCH_NODE_SCRIPT], input=json.dumps(payload), text=True,
                            capture_output=True, timeout=60, env=env)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not NATIVE_T3, reason="native T3 Code binary is not installed")
@pytest.mark.skipif(not shutil.which("node"), reason="Node is required")
def test_settling_reads_and_settles_one_thread_on_a_native_t3_server(native_t3):
    base, env = native_t3
    sandbox = _LocalSandbox(env)
    project_id = read_shell(sandbox, base_dir=str(base))["projects"][0]["id"]
    thread_id = str(uuid.uuid4())
    _dispatch(base, env, {"type": "thread.create", "createdBy": "user", "creationSource": "web",
                          "threadId": thread_id, "projectId": project_id, "title": "Settle fixture",
                          "modelSelection": {"instanceId": "codex", "model": "gpt-6.1-sol"},
                          "runtimeMode": "approval-required", "interactionMode": "default",
                          "branch": None, "worktreePath": None})

    [active] = [t for t in _threads(sandbox, base) if t["id"] == thread_id]
    assert not active.get("settledAt") and active.get("settledOverride") is None

    _dispatch(base, env, {"type": "thread.settle", "threadId": thread_id})

    [settled] = [t for t in _threads(sandbox, base) if t["id"] == thread_id]
    assert settled["settledOverride"] == "settled" and settled["settledAt"]
