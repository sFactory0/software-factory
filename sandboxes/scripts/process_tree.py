"""Stop a T3 server and its descendant processes reliably.

T3 Code starts a persistent ``__process-launcher`` child for provider processes. Native T3 fixtures and the usage
harness keep their server in the caller's process group so the check runner's process-group timeout or cancellation
signal reaches it too. Their own cleanup still stops both the server and its descendants without assuming a private
process group.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import time


def _proc_stat(pid: int) -> tuple[str, int] | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    tail = raw.rsplit(")", 1)[-1].split()
    if len(tail) < 2:
        return None
    try:
        return tail[0], int(tail[1])
    except ValueError:
        return None


def is_process_alive(pid: int) -> bool:
    """Whether ``pid`` is running (a zombie is already stopped for cleanup purposes)."""
    if pid <= 0:
        return False
    if Path("/proc").is_dir():
        stat = _proc_stat(pid)
        return stat is not None and stat[0] not in {"Z", "X"}
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def descendant_pids(pid: int) -> set[int]:
    """Every live descendant of ``pid``, found by parent links in ``/proc``."""
    if not Path("/proc").is_dir():
        return set()
    children: dict[int, list[int]] = {}
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return set()
    for entry in entries:
        if not entry.name.isdigit():
            continue
        stat = _proc_stat(int(entry.name))
        if stat is not None:
            children.setdefault(stat[1], []).append(int(entry.name))
    found: set[int] = set()
    stack = list(children.get(pid, []))
    while stack:
        child = stack.pop()
        if child in found:
            continue
        found.add(child)
        stack.extend(children.get(child, []))
    return found


def _signal_pid(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def stop_process_tree(process: subprocess.Popen, *, grace: float = 10.0) -> None:
    """Stop ``process`` and its descendants, escalating to SIGKILL after ``grace`` seconds, and reap ``process``."""
    pid = getattr(process, "pid", None)
    if not isinstance(pid, int) or pid <= 0:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        return
    known = descendant_pids(pid)
    if process.poll() is None:
        _signal_pid(pid, signal.SIGTERM)
    for child in tuple(known):
        if is_process_alive(child):
            _signal_pid(child, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if process.poll() is None:
            for child in descendant_pids(pid) - known:
                known.add(child)
                _signal_pid(child, signal.SIGTERM)
        if process.poll() is not None and not any(is_process_alive(child) for child in known):
            break
        time.sleep(0.05)
    if process.poll() is None:
        known.update(descendant_pids(pid))
        _signal_pid(pid, signal.SIGKILL)
    for child in tuple(known):
        if is_process_alive(child):
            _signal_pid(child, signal.SIGKILL)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        process.wait()
