"""Exclusive flock on empty lock files: the claim lock inside one sandbox, and the merge lock."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import subprocess
import time

from .model import LockBusy

LOCK_FILES = {"claim": "pending-work-claim.lock", "merge": "pending-work-merge.lock"}
DEFAULT_LOCK_DIR = Path.home() / ".config" / "software-factory"
LOCK_WAIT_SECONDS = 120.0
LOCK_POLL_SECONDS = 0.5


@contextmanager
def exclusive_lock(
    path: Path,
    *,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> Iterator[None]:
    """Hold an exclusive flock on an empty file. The lock lives in the kernel: closing the descriptor
    or exiting the process releases it, and the file is never truncated or deleted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"{path.name} is busy after {wait_seconds:g}s; retry") from None
                time.sleep(poll_seconds)
        yield
    finally:
        os.close(fd)


def run_with_merge_lock(command: list[str], *, lock_dir: Path) -> int:
    """Run a sync-and-merge command while holding the merge lock; return its exit code."""
    with exclusive_lock(lock_dir / LOCK_FILES["merge"]):
        return subprocess.run(command, check=False).returncode
