"""Portable, secret-free transfer of customized and default-following spec sections (schema version 4).

Version 4 carries ``models.writing`` as its stored per-entry delta (ADR 0235 decision 7), next to a ``models``
section that holds only the Builder catalog. A version 3 file is converted to this shape by the format migration.
"""

from sandbox.agent_config._core import (
    canonical, load_default, merge_writing, normalize_legacy_writing_model, validate_document, writing_delta_from,
)
from sandbox.agent_config._models import REGISTRY, RETIRED_SECTIONS, SECTION_MODELS, BuilderCatalog, WritingDelta

from ._plan import FieldChange, InvalidFile, SectionPlan, Skipped

ID = "orchestration_spec"
LABEL = "Orchestration Spec"
_NAMES = tuple(section.name for section in REGISTRY)
_LABELS = {section.name: section.title for section in REGISTRY}
_DELTA_KEYS = {"overrides", "additions", "hidden"}


def export(store) -> dict:
    effective, states = store.get_agent_config()
    customized: dict = {}
    following: list[str] = []
    for name in _NAMES:
        if states[name]["state"] != "customized":
            following.append(name)
        elif name == "models":
            # models.writing travels as writing_delta, so this record holds only the Builder catalog.
            customized[name] = {"builder": effective[name]["builder"]}
        elif name == "writing_model" and states[name]["fallback"]:
            # A removed selection falls back only in effective resolution; the export carries the saved choice (ADR 0235 decision 5).
            customized[name] = store.get_saved_writing_model()
        else:
            customized[name] = effective[name]
    return {"customized": customized, "following": following, "writing_delta": store.get_writing_delta()}


def _read(incoming: dict) -> tuple[dict, list[str], dict]:
    if set(incoming) != {"customized", "following", "writing_delta"}:
        raise InvalidFile("The Orchestration Spec section must name customized, following and writing_delta.")
    custom, following, delta = incoming["customized"], incoming["following"], incoming["writing_delta"]
    if not isinstance(custom, dict) or not isinstance(following, list) or any(not isinstance(x, str) for x in following):
        raise InvalidFile("The Orchestration Spec section has an invalid section list.")
    if not isinstance(delta, dict) or set(delta) != _DELTA_KEYS:
        raise InvalidFile("The Orchestration Spec writing_delta must name overrides, additions and hidden.")
    # An older export may still name a retired section (ADR 0239 decision 6); it is ignored, never an error.
    custom = {name: value for name, value in custom.items() if name not in RETIRED_SECTIONS}
    following = [name for name in following if name not in RETIRED_SECTIONS]
    names = set(custom) | set(following)
    if names != set(_NAMES) or len(following) != len(set(following)) or set(custom) & set(following):
        raise InvalidFile("The Orchestration Spec section must include each known section exactly once.")
    if any(not isinstance(value, dict) for value in custom.values()):
        raise InvalidFile("Each customized Orchestration Spec section must be an object.")
    if "models" in following and any(delta.values()):
        raise InvalidFile("The Orchestration Spec lists models as following, so it cannot carry a writing_delta.")
    return custom, following, delta


def _writing_candidate(custom: dict, following: list[str], incoming: dict, defaults: dict) -> tuple[dict, dict]:
    """The Builder catalog and the canonical Writing Model delta that an import would store (ADR 0235 decisions 2 and 7)."""
    if "models" in following:
        builder = defaults["models"]["builder"]
    else:
        builder = BuilderCatalog.model_validate(custom["models"]).model_dump(mode="json")["builder"]
    delta = WritingDelta.model_validate(incoming).model_dump(mode="json")
    if defaults["writing_model"]["selected"] in delta["hidden"]:
        raise ValueError("The Built-in Default Writing Model cannot be removed.")
    built_in = defaults["models"]["writing"]
    built_in_ids = {entry["id"] for entry in built_in}
    pinned = frozenset(row["id"] for row in delta["overrides"] if row["id"] not in built_in_ids)
    return builder, writing_delta_from(merge_writing(built_in, delta), built_in, pinned)


def plan(store, incoming: dict) -> SectionPlan:
    custom, following, incoming_delta = _read(incoming)
    defaults = load_default()
    current, current_states = store.get_agent_config()
    if current_states["writing_model"]["fallback"]:
        # A removed selection keeps its saved value through an import; the fallback is never written back (ADR 0235 decision 5).
        current = {**current, "writing_model": store.get_saved_writing_model()}
    current_delta = store.get_writing_delta()
    target = dict(current)
    delta = current_delta
    skipped: list[Skipped] = []

    for name in _NAMES:
        if name == "models":
            # The Builder catalog and the Writing Model delta are one candidate: both keep this host's values on a failure.
            try:
                builder, delta = _writing_candidate(custom, following, incoming_delta, defaults)
                target[name] = {"builder": builder, "writing": merge_writing(defaults["models"]["writing"], delta)}
            except Exception as exc:
                skipped.append(Skipped(_LABELS[name], _reason(exc)))
                target[name], delta = current[name], current_delta
            continue
        if name in following:
            target[name] = defaults[name]
            continue
        try:
            parsed = SECTION_MODELS[name].model_validate(custom[name]).model_dump(mode="json")
            if name == "writing_model":
                parsed = normalize_legacy_writing_model(parsed, defaults["models"]["writing"])
            if name == "prompts":
                for field, value in parsed.items():
                    if not value.strip():
                        raise ValueError(f"{field}: The text cannot be empty.")
            target[name] = parsed
        except Exception as exc:
            skipped.append(Skipped(_LABELS[name], _reason(exc)))

    # An imported Writing Model must name an entry of the incoming catalog, or repeat the saved selection, which then
    # falls back with its notice (ADR 0235 decisions 5-6, as save_agent_config accepts a replace). Any other unknown ID
    # keeps the current value (ADR 0132 decision 3).
    saved = store.get_saved_writing_model()
    selected = target["writing_model"]["selected"]
    if selected not in {entry["id"] for entry in target["models"]["writing"]} and selected != (saved or {}).get("selected"):
        skipped.append(Skipped(_LABELS["writing_model"], "The selected Writing Model is not in the catalog."))
        target["writing_model"] = current["writing_model"]

    # Cross-section checks (catalog selection, providers, and secret references) run on the
    # final candidate. If one fails, keep that section's current value and report it.
    for _ in _NAMES:
        try:
            target = validate_document(target)
            break
        except ValueError as exc:
            message = str(exc)
            name = message.split(".", 1)[0].split(":", 1)[0]
            if name not in _NAMES:
                name = next((candidate for candidate in _NAMES if candidate in message), "")
            if not name:
                raise InvalidFile("The Orchestration Spec could not be validated.") from None
            if not any(item.field == _LABELS[name] for item in skipped):
                skipped.append(Skipped(_LABELS[name], _reason(exc)))
            target[name] = current[name]
            if name == "models":
                delta = current_delta
    else:
        raise InvalidFile("The Orchestration Spec could not be validated.")

    # The Writing Model delta is part of the models section: a delta-only change is still a change.
    changed = {name: canonical(current[name]) != canonical(target[name]) for name in _NAMES}
    changed["models"] = changed["models"] or canonical(delta) != canonical(current_delta)
    fields = []
    for name in _NAMES:
        before_state = current_states[name]["state"]
        after_state = "following" if canonical(target[name]) == canonical(defaults[name]) else "customized"
        # Compare content, not just the following/customized state: a customized section that
        # arrives with different content is a change even though both sides are "customized".
        fields.append(FieldChange(name, _LABELS[name], before_state, after_state,
                                  "changed" if changed[name] else "unchanged"))
    status = "unchanged" if not any(changed.values()) else (
        "new" if all(state["state"] == "following" for state in current_states.values()) else "changed"
    )
    result = SectionPlan(ID, LABEL, status, fields=fields, skipped=skipped)
    selected = target["writing_model"]["selected"]
    previous = current["writing_model"]["selected"]
    if selected != previous and not any(item.field == "Writing Model" for item in skipped):
        warning = _writing_model_warning(store, selected)
        if warning:
            result.warnings.append(warning)
    if status != "unchanged":
        # The delta is passed explicitly: a v3 file arrives as migrate_writing_entries' delta, never as hides
        # derived from whichever built-in IDs the file lacks (ADR 0235 decision 4).
        result.apply = lambda: store.save_agent_config(target, replace=True, writing_delta=delta)
    return result


def _reason(exc: Exception) -> str:
    if hasattr(exc, "errors"):
        errors = exc.errors()
        if errors:
            error = errors[0]
            path = ".".join(str(part) for part in error.get("loc", ()))
            message = str(error.get("msg", "The value is invalid.")).removeprefix("Value error, ")
            return f"{path}: {message}" if path else message
    message = str(exc).splitlines()[0]
    return message[:1].upper() + message[1:]


def _writing_model_warning(store, entry_id: str) -> str | None:
    """Preserve the legacy import warning when a Writing Model provider is not signed in."""
    import os
    from sandbox.writing_model._catalog import writing_model_options

    option = next((item for item in writing_model_options(os.environ, store, entry_id) if item.id == entry_id), None)
    if option is None:
        return "This Writing Model is not offered on this Factory until its provider is configured."
    return None if option.issues_ready else f"{option.label}: {option.issues_detail}."
