"""Apply the Writing Model to sandboxes: at launch, and to every running sandbox on demand."""

from __future__ import annotations

from importlib.resources import files
import json
import time
from typing import Any, Callable, Mapping

from sandbox.agent_config._compiler import resolve_effective_spec
from sandbox.agent_config._core import load_default, resolve_writing_entry

_EXEC_TIMEOUT_SECS = 60


def _source() -> str:
    return files("shared").joinpath("writing_model.py").read_text(encoding="utf-8")


def apply_to_sandbox(sandbox: Any, entry: Mapping[str, Any], *, wait_secs: float = 0) -> dict[str, Any]:
    """Run the shared patch step inside a sandbox; T3's settings watcher reloads the file."""
    deadline = time.monotonic() + wait_secs
    while True:
        proc = sandbox.exec("python3", "-c", _source(), "apply", json.dumps(dict(entry)), timeout=_EXEC_TIMEOUT_SECS)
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
    """The saved Writing Model for a launch, or the Built-in Default with a log line."""
    document, note = resolve_effective_spec(config)
    selected = document["writing_model"]["selected"]
    if any(row["id"] == selected for row in document["models"]["writing"]):
        return selected, note
    default = load_default()
    return default["writing_model"]["selected"], "Factory Backend Orchestration Spec has an unknown Writing Model; using the Built-in Default"


def apply_on_launch(sandbox: Any, config: Mapping[str, str], log: Callable[[str], None]) -> None:
    """Best-effort, after T3 is ready: failure never fails a launch. Antigravity lists are warmed first (ADR 0240)."""
    from sandbox.antigravity._warmup import warm_up_on_launch

    warm_up_on_launch(sandbox, log)
    try:
        entry_id, note = resolve_launch_entry(config)
        if note:
            log(f"ℹ️ {note}")
        document, _ = resolve_effective_spec(config)
        if entry_id == document["writing_model"]["selected"]:
            entry = resolve_writing_entry(document)
        else:
            entry = resolve_writing_entry(load_default())
        assert entry is not None
        result = apply_to_sandbox(sandbox, entry, wait_secs=30)
        log(f"✍️ {result.get('message', 'Writing Model not applied')}")
    except Exception as exc:
        log(f"⚠️ Writing Model was not applied: {type(exc).__name__}")


def apply_to_running(entry_id: str) -> list[dict[str, Any]]:
    """Legacy response adapter over the generic Orchestration Spec apply."""
    from sandbox.agent_config._apply import apply_writing_model_to_running

    return apply_writing_model_to_running(entry_id)
