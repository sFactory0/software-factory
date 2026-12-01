"""Retiring a Factory App's footprint inside a live sandbox without deleting anything it shares."""

from __future__ import annotations

import logging
from typing import Any

from ._models import FactoryAppRecord
from ._thread_rpc import settle_thread
from ._workspace import exec_in_sandbox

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
    path = app.workspace_path or (None if app.repo else f"/root/{app.slug}")
    if not path or app.repo_base_path and path.rstrip("/") == app.repo_base_path.rstrip("/"):
        return None
    if not path.startswith("/root/") or path.rstrip("/") == "/root":
        logger.warning("Refusing to act on unsafe workspace path %r for app %s", path, app.app_id)
        return None
    return path


def retire_app_workspace(sb: Any, app: FactoryAppRecord, *, settle_thread_too: bool) -> None:
    """Stops this app's processes and, on request, settles its T3 thread, deleting nothing.

    The shared repository checkout, the app's worktree and branch, its scratch workspace, and every
    T3 Project stay exactly as they are, so removing one Factory App can never take the
    repository or a sibling thread with it. Best effort: each step logs a warning on failure and
    never raises, so a stuck T3 server cannot trap a stale card in the Builder.
    """
    directory = owned_directory(app)
    if directory or app.dev_port:
        try:
            exec_in_sandbox(
                sb, "python3", "-c", _STOP_PROCESSES_SCRIPT, directory or "", str(app.dev_port or ""), timeout=20
            )
        except Exception as exc:
            logger.warning("Could not stop processes for Factory App %s: %s", app.app_id, exc)
    if settle_thread_too and app.thread_id:
        try:
            settle_thread(sb, app.thread_id)
        except Exception as exc:
            logger.warning("Could not settle T3 thread %s for Factory App %s: %s", app.thread_id, app.app_id, exc)
