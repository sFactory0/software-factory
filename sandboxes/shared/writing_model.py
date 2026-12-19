"""Standard-library T3 settings patcher for the selected Writing Model (ADR 0115).

Standard library only: the backend passes the selected Orchestration Spec catalog entry, and
sandboxes run this directly to select that model in T3 Code's ``settings.json``.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

SETTINGS_PATH = "/root/.t3/userdata/settings.json"
SELECTION_KEYS = ("sourceControlWriterModelSelection", "textGenerationModelSelection")


def _instances(settings: Mapping[str, Any]) -> Mapping[str, Any]:
    value = settings.get("providerInstances")
    return value if isinstance(value, dict) else {}


def _enabled(settings: Mapping[str, Any], key: str) -> bool:
    entry = _instances(settings).get(key)
    return isinstance(entry, dict) and bool(entry.get("enabled"))


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def resolve_instance(entry_id: str, entry: Mapping[str, Any], settings: Mapping[str, Any], env: Mapping[str, str]) -> tuple[str | None, str]:
    """Return (T3 provider instance, "") when the entry is usable here, else (None, reason)."""
    if not entry or entry.get("id") != entry_id:
        return None, f"unknown Writing Model '{entry_id}'"
    provider = entry["provider"]
    instances = _instances(settings)
    if provider == "antigravity":
        configured = [k for k, v in instances.items() if isinstance(v, dict)
                      and v.get("driver") == "antigravity" and v.get("enabled")]
        return (configured[0], "") if configured else (None, "no authenticated Antigravity account")
    if provider == "codex":
        if not _enabled(settings, "codex"):
            return None, "the Codex provider is not enabled"
        if not _is_file(Path(env.get("CODEX_HOME") or "/root/.codex") / "auth.json"):
            return None, "Codex has no saved login"
        return "codex", ""
    if provider == "claudeAgent":
        if not _enabled(settings, "claudeAgent"):
            return None, "the Claude provider is not enabled"
        home = env.get("CLAUDE_CONFIG_DIR") or instances["claudeAgent"].get("homePath") or "/root/.claude"
        if not _is_file(Path(home) / ".credentials.json"):
            return None, "Claude has no saved login"
        return "claudeAgent", ""
    if provider == "opencode":
        return ("opencode", "") if _enabled(settings, "opencode") else (None, "the OpenCode provider is not enabled")
    return None, f"unsupported provider '{provider}'"


def selection(entry_id: str, entry: Mapping[str, Any], settings: Mapping[str, Any], env: Mapping[str, str]) -> tuple[dict | None, str]:
    instance, reason = resolve_instance(entry_id, entry, settings, env)
    if instance is None:
        return None, reason
    chosen: dict[str, Any] = {"instanceId": instance, "model": entry["model"]}
    if entry.get("options"):
        chosen["options"] = [dict(option) for option in entry["options"]]
    return chosen, ""


def apply(settings: dict, entry: Mapping[str, Any], env: Mapping[str, str]) -> tuple[bool, str]:
    """Overwrite both T3 selections when usable; otherwise leave them untouched and say why."""
    entry_id = entry.get("id", "unknown")
    label = entry.get("label", entry_id)
    chosen, reason = selection(entry_id, entry, settings, env)
    if chosen is None:
        return False, f"Writing Model {label} is not usable in this sandbox ({reason}); T3 selection left unchanged"
    changed = any(settings.get(key) != chosen for key in SELECTION_KEYS)
    for key in SELECTION_KEYS:
        settings[key] = json.loads(json.dumps(chosen))
    return changed, f"Writing Model {label} selected on {chosen['instanceId']}"


def patch_file(path: str, entry: Mapping[str, Any], env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Atomically patch a T3 settings file; the result is JSON-serializable for exec callers."""
    try:
        with open(path, encoding="utf-8") as handle:
            settings = json.load(handle)
        if not isinstance(settings, dict):
            raise ValueError("settings.json is not an object")
    except FileNotFoundError:
        return {"ok": False, "changed": False, "message": "T3 settings.json does not exist yet"}
    except ValueError as exc:
        return {"ok": False, "changed": False, "message": f"T3 settings.json is unreadable: {exc}"}
    changed, message = apply(settings, entry, os.environ if env is None else env)
    usable = selection(entry.get("id", "unknown"), entry, settings, os.environ if env is None else env)[0] is not None
    if changed:
        directory = os.path.dirname(path) or "."
        descriptor, temporary = tempfile.mkstemp(prefix=".settings-", dir=directory)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(settings, handle, indent=2)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    return {"ok": usable, "changed": changed, "message": message}


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "apply":
        print(json.dumps({"ok": False, "changed": False, "message": "usage: apply <entry-json> [settings-path]"}))
        return 2
    try:
        entry = json.loads(argv[1])
    except ValueError:
        print(json.dumps({"ok": False, "changed": False, "message": "Writing Model entry is invalid"}))
        return 2
    path = argv[2] if len(argv) > 2 else SETTINGS_PATH
    print(json.dumps(patch_file(path, entry)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
