"""Apply the Writing Model to sandboxes: at launch, and to every running sandbox on demand."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from importlib.resources import files
import json
import logging
import os
import time
from typing import Any, Callable, Mapping

import modal
from shared.writing_model import DEFAULT_ENTRY, ENTRIES

logger = logging.getLogger(__name__)
_EXEC_TIMEOUT_SECS = 60


def _source() -> str:
    return files("shared").joinpath("writing_model.py").read_text(encoding="utf-8")


def apply_to_sandbox(sandbox: Any, entry_id: str, *, wait_secs: float = 0) -> dict[str, Any]:
    """Run the shared patch step inside a sandbox; T3's settings watcher reloads the file."""
    deadline = time.monotonic() + wait_secs
    while True:
        proc = sandbox.exec("python3", "-c", _source(), "apply", entry_id, timeout=_EXEC_TIMEOUT_SECS)
        output = proc.stdout.read()
        proc.wait()
        try:
            result = json.loads(output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            result = {"ok": False, "changed": False, "message": "The sandbox did not return a result"}
        if result.get("ok") or "does not exist yet" not in result.get("message", "") or time.monotonic() >= deadline:
            return result
        time.sleep(2)


def resolve_launch_entry(config: Mapping[str, str]) -> tuple[str, str | None]:
    """The saved Writing Model for a launch, or the built-in default with a log line."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or not modal.is_local():
        from sandbox.apps._store import get_default_store
        return get_default_store().get_factory_settings().writing_model, None
    endpoint, user, password = (config.get("MODAL_SANDBOX_ENDPOINT_URL", "").rstrip("/"),
                                config.get("WEB_UI_USERNAME"), config.get("WEB_UI_PASSWORD"))
    try:
        if not (endpoint and user and password):
            raise RuntimeError("Factory Backend credentials are not configured")
        import httpx
        response = httpx.get(endpoint + "/api/settings", auth=(user, password), timeout=15)
        response.raise_for_status()
        entry = response.json().get("writing_model")
        if entry in ENTRIES:
            return entry, None
        raise RuntimeError("unrecognized setting")
    except Exception as exc:
        return DEFAULT_ENTRY, f"Factory Backend settings unavailable ({type(exc).__name__}); using the built-in Writing Model default"


def apply_on_launch(sandbox: Any, config: Mapping[str, str], log: Callable[[str], None]) -> None:
    """Best-effort, after T3 is ready: failure never fails a launch."""
    try:
        entry_id, note = resolve_launch_entry(config)
        if note:
            log(f"ℹ️ {note}")
        result = apply_to_sandbox(sandbox, entry_id, wait_secs=30)
        log(f"✍️ {result.get('message', 'Writing Model not applied')}")
    except Exception as exc:
        log(f"⚠️ Writing Model was not applied: {type(exc).__name__}")


def _apply_one(info: dict[str, Any], entry_id: str) -> dict[str, Any]:
    row = {"sandbox_id": info["id"], "name": info.get("name") or info["id"], "profile": info.get("profile")}
    try:
        from sandbox.lifecycle import lookup_sandbox
        sandbox, _, error = lookup_sandbox(info["id"], info.get("profile"))
        if sandbox is None:
            return {**row, "status": "unreachable", "message": error or "Sandbox not found"}
        result = apply_to_sandbox(sandbox, entry_id)
    except Exception as exc:
        logger.warning("Writing Model apply failed for %s: %s", info["id"], exc)
        return {**row, "status": "unreachable", "message": f"Could not reach the sandbox ({type(exc).__name__})"}
    message = result.get("message", "")
    if "does not exist yet" in message:
        status = "no_t3"
    elif not result.get("ok"):
        status = "skipped"
    else:
        status = "applied" if result.get("changed") else "unchanged"
    return {**row, "status": status, "message": message}


def apply_to_running(entry_id: str) -> list[dict[str, Any]]:
    """Best-effort patch of every running sandbox, with one result row per sandbox."""
    from sandbox.lifecycle import get_sandboxes

    running = [s for s in get_sandboxes(app_name=None, all_apps=True, profile="all") if s.get("running")]
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(running)))) as pool:
        return list(pool.map(lambda info: _apply_one(info, entry_id), running))
