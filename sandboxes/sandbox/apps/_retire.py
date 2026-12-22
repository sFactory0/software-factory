"""Retiring a Factory App's footprint inside a live sandbox without deleting anything it shares."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any, Callable, Literal

from sandbox.model_fallback import _runtime
from ._models import FactoryAppRecord
from ._thread_rpc import settle_thread
from ._workspace import exec_in_sandbox

if TYPE_CHECKING:
    from ._store import FactoryStateStore

logger = logging.getLogger(__name__)

_STOP_PROCESSES_SCRIPT = (
    "import os, signal, sys, time\n"
    "app_dir = os.path.realpath(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else ''\n"
    "port = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else ''\n"
    "self_pid = os.getpid()\n"
    "parent_pid = os.getppid()\n"
    "targets = []\n"
    "for name in os.listdir('/proc'):\n"
    "    if not name.isdigit():\n"
    "        continue\n"
    "    pid = int(name)\n"
    "    if pid in (1, self_pid, parent_pid):\n"
    "        continue\n"
    "    try:\n"
    "        cwd = os.path.realpath(f'/proc/{pid}/cwd')\n"
    "        raw_cmd = open(f'/proc/{pid}/cmdline', 'rb').read().decode('utf-8', 'ignore')\n"
    "        args = [a for a in raw_cmd.split('\\x00') if a]\n"
    "    except Exception:\n"
    "        continue\n"
    "    if any('t3' == os.path.basename(a) for a in args[:2]):\n"
    "        continue\n"
    "    matches_dir = bool(app_dir) and (cwd == app_dir or cwd.startswith(app_dir + '/') or any(\n"
    "        a == app_dir or a.startswith(app_dir + '/') for a in args\n"
    "    ))\n"
    "    matches_port = bool(port) and (\n"
    "        f'PORT={port}' in args or any(args[i:i+2] == ['-p', port] for i in range(len(args) - 1))\n"
    "    )\n"
    "    if matches_dir or matches_port:\n"
    "        targets.append(pid)\n"
    "for sig in (signal.SIGTERM, signal.SIGKILL):\n"
    "    alive = []\n"
    "    for pid in targets:\n"
    "        try:\n"
    "            os.kill(pid, sig)\n"
    "            alive.append(pid)\n"
    "        except ProcessLookupError:\n"
    "            pass\n"
    "        except Exception:\n"
    "            pass\n"
    "    if not alive or sig == signal.SIGKILL:\n"
    "        break\n"
    "    time.sleep(0.4)\n"
    "    targets = alive\n"
)


def owned_directory(app: FactoryAppRecord) -> str | None:
    """The directory only this app works in: its worktree, or its scratch workspace.

    A Target Repository app that never got a worktree owns no directory: the shared checkout
    at `repo_base_path` belongs to every thread in that repository, so it is never claimed.
    """
    if app.imported:
        return None  # Registration does not confer ownership of existing processes.
    path = app.workspace_path or (None if app.repo else f"/root/{app.slug}")
    if not path or app.repo_base_path and path.rstrip("/") == app.repo_base_path.rstrip("/"):
        return None
    if not path.startswith("/root/") or path.rstrip("/") == "/root":
        logger.warning("Refusing to act on unsafe workspace path %r for app %s", path, app.app_id)
        return None
    return path


def retire_app_workspace(sb: Any, app: FactoryAppRecord, *, settle_thread_too: bool) -> bool:
    """Stops this app's processes and, on request, settles its T3 thread, deleting nothing.

    The shared repository checkout, the app's worktree and branch, its scratch workspace, and every
    T3 Project stay exactly as they are, so removing one Factory App can never take the
    repository or a sibling thread with it. Best effort: each step logs a warning on failure and
    never raises, so a stuck T3 server cannot trap a stale card in the Builder. Returns True only
    when every step it was asked to take succeeded.
    """
    ok = True
    directory = owned_directory(app)
    if directory or app.dev_port:
        try:
            rc, _out, err = exec_in_sandbox(
                sb, "python3", "-c", _STOP_PROCESSES_SCRIPT, directory or "", str(app.dev_port or ""), timeout=20
            )
            if rc:
                ok = False
                logger.warning("Could not stop processes for Factory App %s: %s", app.app_id, err.strip() or rc)
        except Exception as exc:
            ok = False
            logger.warning("Could not stop processes for Factory App %s: %s", app.app_id, exc)
    if settle_thread_too and app.thread_id:
        try:
            settle_thread(sb, app.thread_id)
        except Exception as exc:
            ok = False
            logger.warning("Could not settle T3 thread %s for Factory App %s: %s", app.thread_id, app.app_id, exc)
    return ok


SettleOutcome = Literal["settled", "already settled", "skipped", "failed"]
FallbackState = Literal["paused", "already paused", "no enrollment", "not paused", "not checked"]


@dataclass(frozen=True)
class BuilderSettlement:
    """What one settle run did for one Builder Workspace.

    ``fallback`` is the worker's enrollment state after the run's pause step.
    """

    app_id: str
    title: str
    outcome: SettleOutcome
    fallback: FallbackState
    reason: str = ""


def settle_builder_workspaces(
    store: FactoryStateStore,
    running_sandbox: Callable[[str, str | None], Any | None],
) -> list[BuilderSettlement]:
    """Pauses each Builder Workspace's enrolled fallback, then settles its T3 thread (ADR 0129).

    Factory App records are read, never written, and nothing on disk is removed: each thread goes through
    ``retire_app_workspace``. Each sandbox is handled in two passes. The first pauses every enrolled fallback,
    which does not depend on T3 being reachable. The second reads the T3 state once and settles each thread that is
    still active. Running it again finds every fallback paused and every thread settled, so it changes nothing.
    ``running_sandbox(sandbox_id, profile)`` returns the sandbox when it is running, otherwise None.
    """
    apps = store.list_apps()
    results: dict[str, BuilderSettlement] = {}
    by_sandbox: dict[str, list[FactoryAppRecord]] = {}
    for app in apps:
        if not app.sandbox_id:
            results[app.app_id] = _skipped(app, "it never got a sandbox")
        elif not app.thread_id:
            results[app.app_id] = _skipped(app, "it has no T3 thread")
        else:
            by_sandbox.setdefault(app.sandbox_id, []).append(app)
    for sandbox_id, group in by_sandbox.items():
        sb = running_sandbox(sandbox_id, group[0].profile)
        if sb is None:
            results.update({app.app_id: _skipped(app, "its sandbox is not running") for app in group})
        else:
            results.update(_settle_sandbox(sb, sandbox_id, group))
    return [results[app.app_id] for app in apps]


def _skipped(app: FactoryAppRecord, reason: str) -> BuilderSettlement:
    return BuilderSettlement(app.app_id, app.title, "skipped", "not checked", reason)


def _settle_sandbox(sb: Any, sandbox_id: str, apps: list[FactoryAppRecord]) -> dict[str, BuilderSettlement]:
    results: dict[str, BuilderSettlement] = {}
    paused: list[tuple[FactoryAppRecord, FallbackState]] = []
    for app in apps:
        try:
            paused.append((app, _pause_enrolled_fallback(sb, sandbox_id, app.thread_id or "")))
        except Exception as exc:
            results[app.app_id] = BuilderSettlement(
                app.app_id, app.title, "failed", "not paused", f"fallback could not be paused: {exc}"
            )
    if not paused:
        return results
    try:
        threads = {thread["id"]: thread for thread in _runtime.inspect(sb)["threads"]}
    except Exception as exc:
        for app, fallback in paused:
            results[app.app_id] = BuilderSettlement(
                app.app_id, app.title, "failed", fallback, f"T3 state could not be read: {exc}"
            )
        return results
    for app, fallback in paused:
        thread = threads.get(app.thread_id or "")
        if thread is None:
            outcome, reason = "skipped", "its T3 thread no longer exists"
        elif _is_settled(thread):
            outcome, reason = "already settled", ""
        elif retire_app_workspace(sb, app, settle_thread_too=True):
            outcome, reason = "settled", ""
        else:
            outcome, reason = "failed", "a stop or settle step failed; see the warning log, then run again"
        results[app.app_id] = BuilderSettlement(app.app_id, app.title, outcome, fallback, reason)
    return results


def _pause_enrolled_fallback(sb: Any, sandbox_id: str, thread_id: str) -> FallbackState:
    """Pauses the worker's enrollment for one thread. An enrollment that is already paused is left untouched."""
    current = _runtime.state(sb, sandbox_id, thread_id)
    if current is None:
        return "no enrollment"
    if not current.get("enabled"):
        return "already paused"
    confirmed = _runtime.state(sb, sandbox_id, thread_id, pause=True)
    if not confirmed or confirmed.get("enabled"):
        raise RuntimeError("the worker did not confirm the pause")
    return "paused"


def _is_settled(thread: dict[str, Any]) -> bool:
    """The settled test the fallback worker applies to a T3 snapshot thread."""
    if thread.get("settledOverride") == "settled":
        return True
    return bool(thread.get("settledAt")) and thread.get("settledOverride") != "active"
