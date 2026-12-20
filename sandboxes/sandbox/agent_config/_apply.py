"""Apply a compiled Orchestration Spec to each running Development Sandbox."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import importlib.resources
import json
import logging
from typing import Any

from . import _compiler
from ._core import load_default, resolve_writing_entry

logger = logging.getLogger(__name__)
_TIMEOUT_SECS = 90


@dataclass(frozen=True)
class Effect:
    path: str
    effect: str


EFFECTS = (
    Effect(_compiler.CODEX_PATH, "new_session"),
    Effect(_compiler.CLAUDE_PATH, "new_session"),
    Effect(_compiler.CLAUDE_SETTINGS_PATH, "new_session"),
    Effect(_compiler.T3_DEFAULTS_PATH, "new_sandbox"),
    Effect(_compiler.OPENCODE_PATH, "new_session"),
)


def _validate_effects() -> None:
    paths = [effect.path for effect in EFFECTS]
    if len(paths) != len(set(paths)):
        raise ValueError("Orchestration Spec effect table contains duplicate paths")
    if any(effect.effect not in {"live", "new_session", "relaunch", "new_sandbox"} for effect in EFFECTS):
        raise ValueError("Orchestration Spec effect table contains an unknown effect")
    compiled = set(_compiler.compile_files(load_default()))
    if set(paths) != compiled:
        raise ValueError("Orchestration Spec effect table must cover every compiled path exactly once")


_validate_effects()


def _driver() -> str:
    """Check remote file contents, atomically install changes, then run the Writing Model patch."""
    from sandbox._sandbox_startup import INSTALL_DEFAULTS

    patch_source = importlib.resources.files("shared").joinpath("writing_model.py").read_text(encoding="utf-8")
    # INSTALL_DEFAULTS remains the one atomic writer. The driver passes only changed targets to it,
    # avoiding needless replacements while keeping the whole operation inside one sandbox.exec.
    return "\n".join((
        "import json, subprocess, sys",
        "from pathlib import Path",
        "def _same(path, text):",
        "    try: return path.is_file() and not path.is_symlink() and path.read_text(encoding='utf-8') == text",
        "    except (OSError, UnicodeDecodeError): return False",
        "files = json.loads(sys.argv[1])",
        "changed = {name: text for name, text in files.items() if not _same(Path(name), text)}",
        "if changed:",
        "    try: installed = subprocess.run(['python3', '-c', " + repr(INSTALL_DEFAULTS) + ", json.dumps(changed), 'true'], capture_output=True, text=True, timeout=60)",
        "    except subprocess.TimeoutExpired:",
        "        print(json.dumps({'ok': False, 'applied': [], 'message': 'Compiled file install timed out'})); sys.exit(0)",
        "    if installed.returncode:",
        "        print(json.dumps({'ok': False, 'applied': [], 'message': 'Compiled files could not be installed'})); sys.exit(0)",
        "try:",
        "    patch = subprocess.run(['python3', '-c', " + repr(patch_source) + ", 'apply', sys.argv[2], *sys.argv[3:]], capture_output=True, text=True, timeout=60)",
        "    try: result = json.loads(patch.stdout.strip().splitlines()[-1])",
        "    except (ValueError, IndexError): result = {'ok': False, 'changed': False, 'message': 'The sandbox did not return a Writing Model result'}",
        "except subprocess.TimeoutExpired:",
        "    result = {'ok': False, 'changed': False, 'message': 'Writing Model patch timed out'}",
        "applied = list(changed)",
        "if result.get('changed'): applied.append('writing_model')",
        "result.update({'applied': applied})",
        "print(json.dumps(result))",
    ))


def _writing_model_entry(spec: dict[str, Any]) -> dict[str, Any]:
    selected = spec["writing_model"]["selected"]
    entry = resolve_writing_entry(spec)
    if entry is None:
        raise ValueError(f"Unknown Writing Model {selected!r}")
    return entry


def _apply_sandbox(
    info: dict[str, Any], files: dict[str, str], entry: dict[str, Any],
) -> tuple[dict[str, Any], bool, bool]:
    identity = {"id": info["id"], "name": info.get("name") or info["id"], "profile": info.get("profile")}
    effects = {effect.path: effect.effect for effect in EFFECTS}
    try:
        from sandbox.lifecycle import lookup_sandbox

        sandbox, _, error = lookup_sandbox(info["id"], info.get("profile"))
        if sandbox is None:
            return {"sandbox": identity, "ok": False, "applied": [], "needs_new_session": [],
                    "needs_relaunch": [], "needs_new_sandbox": [],
                    "message": error or "Sandbox not found"}, False, True
        process = sandbox.exec(
            "python3", "-c", _driver(), json.dumps(files), json.dumps(entry), timeout=_TIMEOUT_SECS,
        )
        output = process.stdout.read()
        code = process.wait()
        try:
            result = json.loads(output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            result = {"ok": False, "applied": [], "message": "The sandbox did not return an apply result"}
        if code != 0:
            result.update(ok=False, message="The sandbox apply step failed")
        applied = result.get("applied", [])
        pending = {name: [path for path in applied if effects.get(path) == name]
                   for name in ("new_session", "relaunch", "new_sandbox")}
        return {
            "sandbox": identity,
            "ok": bool(result.get("ok")),
            "applied": applied,
            "needs_new_session": pending["new_session"],
            "needs_relaunch": pending["relaunch"],
            "needs_new_sandbox": pending["new_sandbox"],
            "message": result.get("message", ""),
        }, bool(result.get("changed")), False
    except Exception as exc:
        logger.warning("Orchestration Spec apply failed for %s: %s", info["id"], exc)
        return {"sandbox": identity, "ok": False, "applied": [], "needs_new_session": [],
                "needs_relaunch": [], "needs_new_sandbox": [],
                "message": f"Could not reach the sandbox ({type(exc).__name__})"}, False, True


def _apply_running(spec: dict[str, Any]) -> list[tuple[dict[str, Any], bool, bool]]:
    from sandbox.lifecycle import get_sandboxes

    files = _compiler.compile_files(spec)
    entry = _writing_model_entry(spec)
    running = [row for row in get_sandboxes(app_name=None, all_apps=True, profile="all") if row.get("running")]
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(running)))) as pool:
        return list(pool.map(lambda info: _apply_sandbox(info, files, entry), running))


def apply_to_running(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply once per running sandbox, isolating failures and bounding each sandbox exec."""
    return [row for row, _, _ in _apply_running(spec)]


def apply_writing_model_to_running(entry_id: str) -> list[dict[str, Any]]:
    """Legacy Writing Model response shape, backed by the generic apply operation."""
    from sandbox.apps._store import get_default_store

    spec = get_default_store().get_agent_config()[0]
    # Preserve the legacy endpoint's selected entry argument even if a caller races a save.
    spec = {**spec, "writing_model": {**spec["writing_model"], "selected": entry_id}}
    legacy = []
    for row, writing_model_changed, unreachable in _apply_running(spec):
        message = row["message"]
        if "does not exist yet" in message:
            status = "no_t3"
        elif not row["ok"]:
            status = "unreachable" if unreachable else "skipped"
        else:
            status = "applied" if writing_model_changed else "unchanged"
        sandbox = row["sandbox"]
        legacy.append({"sandbox_id": sandbox["id"], "name": sandbox["name"], "profile": sandbox["profile"],
                       "status": status, "message": message})
    return legacy
