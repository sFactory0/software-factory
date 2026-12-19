"""Cleanup of throwaway T3 servers and the descendants they start."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

from scripts import t3_usage_harness
from scripts.process_tree import is_process_alive, stop_process_tree

_TREE = """
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

pid_file = Path(sys.argv[1])
mode = sys.argv[2]
role = sys.argv[3] if len(sys.argv) > 3 else "parent"
child_file = pid_file.with_name(pid_file.name + ".child")
if mode == "ignore":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if role == "child":
    child_file.write_text(str(os.getpid()))
    while True:
        time.sleep(0.1)
subprocess.Popen([sys.executable, __file__, str(pid_file), mode, "child"])
deadline = time.monotonic() + 10
while not child_file.exists():
    if time.monotonic() > deadline:
        raise SystemExit("child did not start")
    time.sleep(0.02)
pid_file.write_text(str(os.getpid()))
while True:
    time.sleep(0.1)
"""


def _start_tree(tmp_path: Path, mode: str) -> tuple[subprocess.Popen, tuple[int, int]]:
    script = tmp_path / "tree.py"
    script.write_text(_TREE, encoding="utf-8")
    pids = tmp_path / "pids"
    pids.mkdir()
    parent_file = pids / "parent.pid"
    child_file = pids / "parent.pid.child"
    process = subprocess.Popen(
        [sys.executable, str(script), str(parent_file), mode],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 10
    while not (parent_file.exists() and child_file.exists()):
        if process.poll() is not None:
            raise AssertionError(f"synthetic process tree exited with {process.returncode}")
        if time.monotonic() > deadline:
            raise AssertionError("synthetic process tree did not start")
        time.sleep(0.02)
    return process, (int(parent_file.read_text()), int(child_file.read_text()))


def _wait_dead(pids: tuple[int, int], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(is_process_alive(pid) for pid in pids):
            return
        time.sleep(0.05)
    raise AssertionError(f"processes survived cleanup: {[pid for pid in pids if is_process_alive(pid)]}")


def _cleanup(process: subprocess.Popen, pids: tuple[int, int] | None) -> None:
    if process.poll() is None:
        stop_process_tree(process, grace=0.1)
    if pids:
        for pid in pids:
            if is_process_alive(pid):
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass


def test_stop_process_tree_terminates_parent_and_child_cooperatively(tmp_path):
    process, pids = _start_tree(tmp_path, "term")
    try:
        stop_process_tree(process, grace=3)
        assert process.poll() is not None, "the parent is reaped"
        _wait_dead(pids)
    finally:
        _cleanup(process, pids)


def test_stop_process_tree_escalates_and_kills_a_sigterm_ignoring_tree(tmp_path):
    process, pids = _start_tree(tmp_path, "ignore")
    try:
        stop_process_tree(process, grace=0.2)
        assert process.poll() is not None, "the parent is reaped after escalation"
        _wait_dead(pids)
    finally:
        _cleanup(process, pids)


def test_usage_harness_server_cleanup_stops_the_server_and_its_child(tmp_path):
    process, pids = _start_tree(tmp_path, "term")
    try:
        t3_usage_harness._stop_server(process)
        assert process.poll() is not None
        _wait_dead(pids)
    finally:
        _cleanup(process, pids)
