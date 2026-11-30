"""Writing Model catalog and T3 Code settings patch (ADR 0115).

Standard library only: the Factory Backend imports it for the catalog, and sandboxes run
it directly (``python3 writing_model.py apply <entry-id>``) to select the factory-managed
model in T3 Code's ``settings.json``.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

DEFAULT_ENTRY = "antigravity-hydrogen-low"
SETTINGS_PATH = "/root/.t3/userdata/settings.json"
SELECTION_KEYS = ("sourceControlWriterModelSelection", "textGenerationModelSelection")
# Account preference only; this chooses which signed-in Antigravity account serves the model.
ANTIGRAVITY_ORDER = ("antigravity-anv", "antigravity-mgh", "antigravity")

# The curated list: one low-effort drafting model per provider, no picker for effort.
ENTRIES: dict[str, dict[str, Any]] = {
    "antigravity-hydrogen-low": {
        "provider": "antigravity", "model": "gemini-4-hydrogen-low",
        "label": "Antigravity · Gemini 4 Hydrogen Low", "options": None,
    },
    "codex-luna": {
        "provider": "codex", "model": "gpt-6-luna",
        "label": "Codex · GPT-6 Luna (low)", "options": [{"id": "reasoningEffort", "value": "low"}],
    },
    "claude-haiku": {
        "provider": "claudeAgent", "model": "claude-haiku-5-5",
        "label": "Claude · Haiku 5.5 (low)", "options": [{"id": "effort", "value": "low"}],
    },
    "opencode-mimo-free": {
        "provider": "opencode", "model": "opencode/mimo-v2.6-flash-free",
        "label": "OpenCode · MiMo v2.6 Flash (free)", "options": None,
    },
}


def _instances(settings: Mapping[str, Any]) -> Mapping[str, Any]:
    value = settings.get("providerInstances")
    return value if isinstance(value, dict) else {}


def _enabled(settings: Mapping[str, Any], key: str) -> bool:
    entry = _instances(settings).get(key)
    return isinstance(entry, dict) and bool(entry.get("enabled"))


def resolve_instance(entry_id: str, settings: Mapping[str, Any], env: Mapping[str, str]) -> tuple[str | None, str]:
    """Return (T3 provider instance, "") when the entry is usable here, else (None, reason)."""
    entry = ENTRIES.get(entry_id)
    if entry is None:
        return None, f"unknown Writing Model '{entry_id}'"
    provider = entry["provider"]
    instances = _instances(settings)
    if provider == "antigravity":
        configured = [k for k, v in instances.items() if isinstance(v, dict)
                      and v.get("driver") == "antigravity" and v.get("enabled")]
        for candidate in ANTIGRAVITY_ORDER:
            if candidate in configured:
                return candidate, ""
        return (configured[0], "") if configured else (None, "no authenticated Antigravity account")
    if provider == "codex":
        if not _enabled(settings, "codex"):
            return None, "the Codex provider is not enabled"
        if not (Path(env.get("CODEX_HOME") or "/root/.codex") / "auth.json").is_file():
            return None, "Codex has no saved login"
        return "codex", ""
    if provider == "claudeAgent":
        if not _enabled(settings, "claudeAgent"):
            return None, "the Claude provider is not enabled"
        home = env.get("CLAUDE_CONFIG_DIR") or instances["claudeAgent"].get("homePath") or "/root/.claude"
        if not (Path(home) / ".credentials.json").is_file():
            return None, "Claude has no saved login"
        return "claudeAgent", ""
    if provider == "opencode":
        return ("opencode", "") if _enabled(settings, "opencode") else (None, "the OpenCode provider is not enabled")
    return None, f"unsupported provider '{provider}'"


def selection(entry_id: str, settings: Mapping[str, Any], env: Mapping[str, str]) -> tuple[dict | None, str]:
    instance, reason = resolve_instance(entry_id, settings, env)
    if instance is None:
        return None, reason
    entry = ENTRIES[entry_id]
    chosen: dict[str, Any] = {"instanceId": instance, "model": entry["model"]}
    if entry["options"]:
        chosen["options"] = [dict(option) for option in entry["options"]]
    return chosen, ""


def apply(settings: dict, entry_id: str, env: Mapping[str, str]) -> tuple[bool, str]:
    """Overwrite both T3 selections when usable; otherwise leave them untouched and say why."""
    entry = ENTRIES.get(entry_id)
    label = entry["label"] if entry else entry_id
    chosen, reason = selection(entry_id, settings, env)
    if chosen is None:
        return False, f"Writing Model {label} is not usable in this sandbox ({reason}); T3 selection left unchanged"
    changed = any(settings.get(key) != chosen for key in SELECTION_KEYS)
    for key in SELECTION_KEYS:
        settings[key] = json.loads(json.dumps(chosen))
    return changed, f"Writing Model {label} selected on {chosen['instanceId']}"


def patch_file(path: str, entry_id: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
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
    changed, message = apply(settings, entry_id, os.environ if env is None else env)
    usable = selection(entry_id, settings, os.environ if env is None else env)[0] is not None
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
        print(json.dumps({"ok": False, "changed": False, "message": "usage: apply <entry-id> [settings-path]"}))
        return 2
    path = argv[2] if len(argv) > 2 else SETTINGS_PATH
    print(json.dumps(patch_file(path, argv[1])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
