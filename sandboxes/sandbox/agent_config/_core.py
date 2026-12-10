"""Built-in Default loading, validation, and section resolution."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any

import yaml
from pydantic import ValidationError
from shared.yaml_loader import load_yaml_file, load_yaml_text

from ._models import REGISTRY, SECTION_MODELS

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "shared" / "agent-config.yaml"
_EFFORT_OPTION_IDS = ("reasoningEffort", "effort", "thought_level", "variant")
_LEGACY_HYDROGEN_ID = "antigravity-hydrogen-low"
_NORMALIZED_HYDROGEN_ID = "antigravity-hydrogen"


def normalize_legacy_writing_model(writing_cfg: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize retired ``antigravity-hydrogen-low`` selections to normalized Hydrogen + low effort."""
    selected = writing_cfg.get("selected")
    ids = {entry["id"] for entry in entries}
    if selected == _LEGACY_HYDROGEN_ID and _LEGACY_HYDROGEN_ID not in ids and _NORMALIZED_HYDROGEN_ID in ids:
        return {"selected": _NORMALIZED_HYDROGEN_ID, "effort": writing_cfg.get("effort") or "low"}
    return dict(writing_cfg)


def resolve_writing_entry(spec: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve the selected Writing Model catalog entry with effective effort options."""
    writing_cfg = spec.get("writing_model") or {}
    selected = writing_cfg.get("selected")
    entries = spec.get("models", {}).get("writing", [])
    entry = next((row for row in entries if row["id"] == selected), None)
    if entry is None:
        return None
    resolved = dict(entry)
    legacy_options = [dict(o) for o in (entry.get("options") or [])]
    effort = writing_cfg.get("effort")
    if effort is None:
        effort = next((o["value"] for o in legacy_options if o.get("id") in _EFFORT_OPTION_IDS), None)
    if effort is None:
        effort = entry.get("default_effort")
    option_key = entry.get("option_key") or next(
        (o["id"] for o in legacy_options if o.get("id") in _EFFORT_OPTION_IDS), None
    )
    if option_key and effort:
        resolved["options"] = [{"id": option_key, "value": effort}]
        resolved["effort"] = effort
    elif legacy_options:
        resolved["options"] = legacy_options
    return resolved


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def section_hash(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def load_default() -> dict[str, dict[str, Any]]:
    return validate_document(load_yaml_file(DEFAULT_PATH))


def parse_yaml(text: str):
    return load_yaml_text(text)


def _validate_providers(data: dict[str, Any]) -> None:
    from sandbox.providers import ids

    known = set(ids())
    for index, rule in enumerate(data.get("fallback", {}).get("rules", [])):
        if rule.get("provider") not in known:
            raise ValueError(f"fallback.rules.{index}: unknown provider {rule.get('provider')!r}")


def _validate_secret_refs(value: Any, path: str = "opencode") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"headers", "env", "environment"}:
                values = child if isinstance(child, list) else child.values() if isinstance(child, dict) else [child]
                for secret in values:
                    if isinstance(secret, str) and not re.fullmatch(r"\{env:[A-Za-z_][A-Za-z0-9_]*\}", secret):
                        raise ValueError(f"{path}.{key}: secret values must use {{env:NAME}} references")
            _validate_secret_refs(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_secret_refs(child, f"{path}.{index}")


def validate_document(data: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("document: expected a mapping")
    unknown = set(data) - set(SECTION_MODELS)
    if unknown:
        raise ValueError(f"document: unknown section {sorted(unknown)[0]!r}")
    result = {}
    errors = []
    for section in REGISTRY:
        if section.name not in data:
            errors.append(f"{section.name}: section is required")
            continue
        try:
            result[section.name] = SECTION_MODELS[section.name].model_validate(data[section.name]).model_dump(mode="json")
        except ValidationError as exc:
            for error in exc.errors():
                path = ".".join(str(part) for part in error["loc"])
                errors.append(f"{section.name}.{path}: {error['msg']}")
    if errors:
        raise ValueError("\n".join(errors))
    _validate_providers(result)
    _validate_secret_refs(result["opencode"])
    writing_entries = {entry["id"]: entry for entry in result["models"]["writing"]}
    if len(writing_entries) != len(result["models"]["writing"]):
        raise ValueError("models.writing: entry IDs must be unique")
    for entry in result["models"]["writing"]:
        if entry.get("default_effort") is not None and entry.get("efforts") and entry["default_effort"] not in entry["efforts"]:
            raise ValueError(f"models.writing.{entry['id']}.default_effort: must be one of {', '.join(entry['efforts'])}")
    selected_id = result["writing_model"]["selected"]
    if selected_id not in writing_entries:
        raise ValueError("writing_model.selected: must name a catalog entry")
    writing_effort = result["writing_model"].get("effort")
    supported_efforts = writing_entries[selected_id].get("efforts") or []
    if writing_effort is not None and supported_efforts and writing_effort not in supported_efforts:
        raise ValueError(f"writing_model.effort: must be one of {', '.join(supported_efforts)}")
    if writing_effort is None:
        result["writing_model"].pop("effort", None)
    return result


def resolve(default: dict[str, dict[str, Any]], stored: dict[str, Any] | None) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    stored = stored or {}
    effective, states = {}, {}
    for name, built_in in default.items():
        record = stored.get(name)
        customized = bool(record)
        effective[name] = record["content"] if customized else built_in
        states[name] = {
            "state": "customized" if customized else "following",
            "default_changed": customized and record["default_hash"] != section_hash(built_in),
        }
    return effective, states


def custom_record(content: dict[str, Any], default: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if canonical(content) == canonical(default):
        return None
    if existing and canonical(existing["content"]) == canonical(content):
        # An unchanged section keeps its recorded default hash and saved-at, so saving some other
        # section (or the whole document in the raw editor) never clears a "default changed" flag.
        return existing
    return {"content": content, "default_hash": section_hash(default), "saved_at": datetime.now(timezone.utc).isoformat()}


def yaml_text(document: dict[str, Any]) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, default_flow_style=False)
