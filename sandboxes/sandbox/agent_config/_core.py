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

from ._models import REGISTRY, RETIRED_PROMPT_KEYS, RETIRED_SECTIONS, SECTION_MODELS, WritingDelta

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "shared" / "agent-config.yaml"
_EFFORT_OPTION_IDS = ("reasoningEffort", "effort", "thought_level", "variant")
_LEGACY_HYDROGEN_IDS = ("antigravity-hydrogen-low", "antigravity-hydrogen")
_NORMALIZED_HYDROGEN_ID = "antigravity-helium"


def normalize_legacy_writing_model(writing_cfg: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize retired Hydrogen Writing Model ids (``antigravity-hydrogen`` and ``-low``) to Helium, keeping the saved effort."""
    selected = writing_cfg.get("selected")
    ids = {entry["id"] for entry in entries}
    if selected in _LEGACY_HYDROGEN_IDS and selected not in ids and _NORMALIZED_HYDROGEN_ID in ids:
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
    document = validate_document(load_yaml_file(DEFAULT_PATH))
    if document["writing_model"]["selected"] not in {entry["id"] for entry in document["models"]["writing"]}:
        raise ValueError("writing_model.selected: the Built-in Default must name a catalog entry")
    return document


def parse_yaml(text: str):
    return load_yaml_text(text)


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


def without_retired(data: dict[str, Any]) -> dict[str, Any]:
    """Drop retired sections and prompt keys (ADR 0239 decision 6). A save or import ignores them; it never fails."""
    kept = {name: value for name, value in data.items() if name not in RETIRED_SECTIONS}
    prompts = kept.get("prompts")
    if isinstance(prompts, dict) and any(key in prompts for key in RETIRED_PROMPT_KEYS):
        kept["prompts"] = {key: value for key, value in prompts.items() if key not in RETIRED_PROMPT_KEYS}
    return kept


def validate_document(data: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("document: expected a mapping")
    data = without_retired(data)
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
    _validate_secret_refs(result["opencode"])
    writing_entries = {entry["id"]: entry for entry in result["models"]["writing"]}
    if len(writing_entries) != len(result["models"]["writing"]):
        raise ValueError("models.writing: entry IDs must be unique")
    for entry in result["models"]["writing"]:
        if entry.get("default_effort") is not None and entry.get("efforts") and entry["default_effort"] not in entry["efforts"]:
            raise ValueError(f"models.writing.{entry['id']}.default_effort: must be one of {', '.join(entry['efforts'])}")
    # A selection missing from the catalog is not refused here: resolve() falls back to the
    # Built-in Default selection and reports it (ADR 0235 decision 5).
    selected_id = result["writing_model"]["selected"]
    writing_effort = result["writing_model"].get("effort")
    supported_efforts = (writing_entries.get(selected_id) or {}).get("efforts") or []
    if writing_effort is not None and supported_efforts and writing_effort not in supported_efforts:
        raise ValueError(f"writing_model.effort: must be one of {', '.join(supported_efforts)}")
    if writing_effort is None:
        result["writing_model"].pop("effort", None)
    return result


def stored_view(name: str, section: dict[str, Any]) -> dict[str, Any]:
    """The part of a section that a Customized Section stores as a full copy (ADR 0235 decision 3).

    ``models.writing`` is stored as a per-entry delta instead, so the ``models`` record holds only
    the Builder catalog, which stays section-level.
    """
    return {"builder": section["builder"]} if name == "models" else section


def writing_delta_from(
    entries: list[dict[str, Any]], default_entries: list[dict[str, Any]], pinned_ids: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Store a merged Writing Model catalog as a delta against the Built-in Default (ADR 0235 decision 2).

    A built-in ID that is absent from the catalog is an explicit hide. Reordering is not stored.
    ``pinned_ids`` are overrides whose built-in entry a later default removed (decision 3); they stay overrides.
    """
    built_in = {entry["id"]: entry for entry in default_entries}
    present = {entry["id"] for entry in entries}

    def is_override(entry: dict[str, Any]) -> bool:
        if entry["id"] in built_in:
            return canonical(entry) != canonical(built_in[entry["id"]])
        return entry["id"] in pinned_ids

    return {
        "overrides": [e for e in entries if is_override(e)],
        "additions": [e for e in entries if e["id"] not in built_in and e["id"] not in pinned_ids],
        "hidden": [entry_id for entry_id in built_in if entry_id not in present],
    }


def migrate_writing_entries(entries: list[dict[str, Any]], default_entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert a stored full catalog once (ADR 0235 decision 4). Missing built-in IDs follow the new default."""
    return {**writing_delta_from(entries, default_entries), "hidden": []}


def merge_writing(default_entries: list[dict[str, Any]], delta: dict[str, Any]) -> list[dict[str, Any]]:
    """Resolve ``models.writing`` per entry (ADR 0235 decision 3).

    Order: built-in entries; overrides by ID; additions; explicit hides last. An override whose
    built-in entry was removed stays, pinned. An addition whose ID is now built in is an override.
    """
    built_in_ids = {entry["id"] for entry in default_entries}
    hidden = set(delta.get("hidden", []))
    replacements = {entry["id"]: entry for entry in delta.get("overrides", [])}
    additions = []
    for entry in delta.get("additions", []):
        if entry["id"] in built_in_ids:
            replacements.setdefault(entry["id"], entry)
        else:
            additions.append(entry)
    pinned = [entry for entry in delta.get("overrides", []) if entry["id"] not in built_in_ids]
    merged = [replacements.get(entry["id"], entry) for entry in default_entries if entry["id"] not in hidden]
    merged += [entry for entry in [*pinned, *additions] if entry["id"] not in hidden]
    return merged


def _has_writing_delta(delta: dict[str, Any]) -> bool:
    return any(delta.get(key) for key in ("overrides", "additions", "hidden"))


def raw_view(document: dict[str, Any], writing_delta: dict[str, Any]) -> dict[str, Any]:
    """The raw YAML view: ``models.writing`` is the stored delta, and the merged catalog stays in the structured table (#716 Q2)."""
    return {**document, "models": {**document["models"], "writing": writing_delta}}


def read_raw_document(parsed: Any, defaults: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Read a raw YAML document whose ``models.writing`` is a stored delta or a full catalog (ADR 0235 decision 2).

    Returns the validated document with the merged catalog, and the delta it names; the delta is None for a full catalog,
    which a save converts against the Built-in Default.
    """
    models = parsed.get("models") if isinstance(parsed, dict) else None
    writing = models.get("writing") if isinstance(models, dict) else None
    if not isinstance(writing, dict):
        return validate_document(parsed), None
    try:
        delta = WritingDelta.model_validate(writing).model_dump(mode="json")
    except ValidationError as exc:
        raise ValueError("\n".join(
            f"models.writing.{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
        )) from None
    merged = merge_writing(defaults["models"]["writing"], delta)
    return validate_document({**parsed, "models": {**models, "writing": merged}}), delta


def refuse_writing_save(
    document: dict[str, Any], hidden: list[str], default_selected: str, saved_selection: str | None, *,
    carries_saved_selection: bool,
) -> None:
    """The writing refusals a save applies (ADR 0235 decisions 5 and 6). Validation and save share them, so they agree."""
    if default_selected in hidden:
        raise ValueError("models.writing: the Built-in Default Writing Model cannot be removed")
    known = {entry["id"] for entry in document["models"]["writing"]}
    selected = document["writing_model"]["selected"]
    if selected not in known and not (carries_saved_selection and selected == saved_selection):
        raise ValueError("writing_model.selected: must name a catalog entry")


def resolve(
    default: dict[str, dict[str, Any]],
    stored: dict[str, Any] | None,
    writing_delta: dict[str, Any] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Resolve the effective spec. Sections are whole; ``models.writing`` merges per entry (ADR 0235)."""
    stored = stored or {}
    delta = writing_delta or {}
    effective, states = {}, {}
    for name, built_in in default.items():
        record = stored.get(name)
        if name == "models":
            builder = record["content"].get("builder", built_in["builder"]) if record else built_in["builder"]
            effective[name] = {"builder": builder, "writing": merge_writing(built_in["writing"], delta)}
            customized = bool(record) or _has_writing_delta(delta)
            default_changed = bool(record) and record["default_hash"] != section_hash(stored_view(name, built_in))
        else:
            effective[name] = record["content"] if record else built_in
            customized = bool(record)
            default_changed = customized and record["default_hash"] != section_hash(built_in)
        states[name] = {"state": "customized" if customized else "following", "default_changed": default_changed}
    states["writing_model"]["fallback"] = None
    saved = normalize_legacy_writing_model(effective["writing_model"], effective["models"]["writing"])
    ids = {entry["id"] for entry in effective["models"]["writing"]}
    if saved["selected"] not in ids:
        # The saved selection is left untouched; only the effective selection falls back (ADR 0235 decision 5).
        effective["writing_model"] = dict(default["writing_model"])
        states["writing_model"]["fallback"] = {
            "removed": saved["selected"],
            "to": default["writing_model"]["selected"],
            "reason": "removed_from_built_in_catalog",
        }
    else:
        effective["writing_model"] = saved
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
