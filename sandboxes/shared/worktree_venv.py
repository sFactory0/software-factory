#!/usr/bin/python3
"""Resolve the Python environment of the current Git worktree (ADR 0174).

The image links this file from `/opt/sf-worktree-bin` under the names of the
tools it stands in for (`python3`, `pytest`, `pip`, `modal-sandbox`, ...). The
resolver runs the nearest `.venv/bin/<name>` above the working directory,
creates a **Worktree Virtualenv** on first use when the directory is a linked
Git worktree and Modal tooling is enabled, and otherwise falls through to the
**Sandbox Virtualenv** already on `PATH`.

A failed install only warns on stderr; the wrapped command still runs from the
shared environment instead of being blocked.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

PREFIX = "sf-worktree-venv"
VENV = ".venv"
BOOTSTRAP = "repo-bootstrap"
REQUIREMENTS = "requirements.txt"

Runner = Callable[..., subprocess.CompletedProcess[str]]


def _ancestors(start: Path) -> list[Path]:
    resolved = Path(start).resolve()
    return [resolved, *resolved.parents]


def _executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def find_existing_venv(start: Path, name: str) -> Path | None:
    """The nearest `.venv/bin/<name>`, not crossing the repository boundary."""
    for directory in _ancestors(start):
        candidate = directory / VENV / "bin" / name
        if _executable(candidate):
            return candidate
        if (directory / ".git").exists():
            return None
    return None


def find_worktree_root(start: Path) -> Path | None:
    """The linked worktree root above `start`, or None in the main checkout."""
    for directory in _ancestors(start):
        marker = directory / ".git"
        if marker.is_file():
            return directory
        if marker.is_dir():
            return None
    return None


def _warn(message: str) -> None:
    print(f"{PREFIX}: {message}", file=sys.stderr, flush=True)


def filtered_path(exclude: Path | None) -> str:
    """`PATH` without the resolver's own directory."""
    entries: list[str] = []
    excluded = Path(os.path.abspath(exclude)) if exclude is not None else None
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        if excluded is not None and Path(os.path.abspath(entry)) == excluded:
            continue
        entries.append(entry)
    return os.pathsep.join(entries)


def which(name: str, *, exclude: Path | None = None) -> str | None:
    return shutil.which(name, path=filtered_path(exclude))


def _lock_path(root: Path) -> Path:
    """A per-worktree lock outside the repository, so it never dirties `git status`."""
    digest = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"{PREFIX}-{digest}.lock"


def _has_fileno(stream: object) -> bool:
    fileno = getattr(stream, "fileno", None)
    if fileno is None:
        return False
    try:
        fileno()
    except (OSError, ValueError):
        return False
    return True


def _run_bootstrap(
    argv: list[str],
    environment: dict[str, str],
    *,
    runner: Runner,
) -> subprocess.CompletedProcess[str]:
    """Run bootstrap with its stdout on stderr so wrapped stdout stays clean."""
    if _has_fileno(sys.stderr):
        return runner(argv, env=environment, stdout=sys.stderr)
    # Captured or embedded stderr may have no real file descriptor. Spool to a
    # temporary file rather than an unbounded pipe and forward it afterwards.
    with tempfile.TemporaryFile(
        mode="w+", encoding="utf-8", errors="replace"
    ) as capture:
        result = runner(argv, env=environment, stdout=capture)
        capture.seek(0)
        output = capture.read()
    if output:
        sys.stderr.write(output)
        sys.stderr.flush()
    return result


def _install(
    root: Path,
    *,
    runner: Runner = subprocess.run,
    exclude: Path | None = None,
) -> None:
    bootstrap = which(BOOTSTRAP, exclude=exclude)
    if bootstrap is None:
        raise FileNotFoundError(f"{BOOTSTRAP} is not on PATH")
    environment = dict(os.environ)
    environment["PATH"] = filtered_path(exclude)
    # Bootstrap progress, including pnpm/npm/uv child output, must never reach
    # stdout: Git reads credential-helper output there (ADR 0174, issue #641).
    result = _run_bootstrap(
        [bootstrap, "--directory", str(root), "--include", "python"],
        environment,
        runner=runner,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{BOOTSTRAP} exited {result.returncode}")


def ensure_venv(
    root: Path,
    name: str,
    *,
    runner: Runner = subprocess.run,
    exclude: Path | None = None,
) -> Path | None:
    """The worktree's `.venv/bin/<name>`, creating the venv once when allowed."""
    python = root / VENV / "bin" / "python"
    if python.exists():
        candidate = root / VENV / "bin" / name
        return candidate if _executable(candidate) else None
    if os.environ.get("ENABLE_MODAL") != "1":
        return None
    if not (root / REQUIREMENTS).is_file():
        return None
    try:
        with open(_lock_path(root), "a+", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not python.exists():
                _install(root, runner=runner, exclude=exclude)
    except (OSError, RuntimeError) as error:
        _warn(f"could not create {root / VENV}: {error}")
        return None
    candidate = root / VENV / "bin" / name
    return candidate if _executable(candidate) else None


def activate(target: Path) -> None:
    """Point the child process at the chosen venv the way `activate` would."""
    venv_root = target.parent.parent
    if not (venv_root / "pyvenv.cfg").is_file():
        return
    os.environ["VIRTUAL_ENV"] = str(venv_root)
    entries = [
        entry
        for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry
        and Path(os.path.abspath(entry)) != Path(os.path.abspath(target.parent))
    ]
    os.environ["PATH"] = os.pathsep.join([str(target.parent), *entries])


def resolve_target(
    name: str,
    *,
    cwd: Path | None = None,
    exclude: Path | None = None,
) -> Path | None:
    start = Path.cwd() if cwd is None else Path(cwd)
    existing = find_existing_venv(start, name)
    if existing is not None:
        return existing
    root = find_worktree_root(start)
    if root is None:
        return None
    return ensure_venv(root, name, exclude=exclude)


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    name = Path(sys.argv[0]).name
    if name == PREFIX:
        _warn("invoke through a symlink named after the tool to resolve")
        return 2
    exclude = Path(os.path.abspath(__file__)).parent
    target = resolve_target(name, exclude=exclude)
    resolved = str(target) if target is not None else which(name, exclude=exclude)
    if resolved is None:
        _warn(f"{name}: no executable found on PATH")
        return 127
    if os.path.realpath(resolved) == os.path.realpath(__file__):
        _warn(f"{name}: resolved back to the resolver")
        return 127
    activate(Path(resolved))
    os.execve(resolved, [resolved, *arguments], os.environ)
    return 127  # `execve` only returns on failure.


if __name__ == "__main__":
    raise SystemExit(main())
