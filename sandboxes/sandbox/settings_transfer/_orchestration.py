"""Portable, secret-free transfer of customized and default-following spec sections."""

from sandbox.agent_config._core import canonical, load_default, normalize_legacy_writing_model, validate_document
from sandbox.agent_config._models import REGISTRY, RETIRED_SECTIONS, SECTION_MODELS

from ._plan import FieldChange, InvalidFile, SectionPlan, Skipped

ID = "orchestration_spec"
LABEL = "Orchestration Spec"
_NAMES = tuple(section.name for section in REGISTRY)
_LABELS = {section.name: section.title for section in REGISTRY}


def export(store) -> dict:
    effective, states = store.get_agent_config()
    customized = {name: effective[name] for name in _NAMES if states[name]["state"] == "customized"}
    following = [name for name in _NAMES if states[name]["state"] == "following"]
    return {"customized": customized, "following": following}


def _read(incoming: dict) -> tuple[dict, list[str]]:
    if set(incoming) != {"customized", "following"}:
        raise InvalidFile("The Orchestration Spec section must name customized and following sections.")
    custom, following = incoming["customized"], incoming["following"]
    if not isinstance(custom, dict) or not isinstance(following, list) or any(not isinstance(x, str) for x in following):
        raise InvalidFile("The Orchestration Spec section has an invalid section list.")
    # An older export may still name a retired section (ADR 0239 decision 6); it is ignored, never an error.
    custom = {name: value for name, value in custom.items() if name not in RETIRED_SECTIONS}
    following = [name for name in following if name not in RETIRED_SECTIONS]
    names = set(custom) | set(following)
    if names != set(_NAMES) or len(following) != len(set(following)) or set(custom) & set(following):
        raise InvalidFile("The Orchestration Spec section must include each known section exactly once.")
    if any(not isinstance(value, dict) for value in custom.values()):
        raise InvalidFile("Each customized Orchestration Spec section must be an object.")
    return custom, following


def plan(store, incoming: dict) -> SectionPlan:
    custom, following = _read(incoming)
    defaults = load_default()
    current, current_states = store.get_agent_config()
    target = dict(current)
    skipped: list[Skipped] = []

    for name in _NAMES:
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

    # An imported Writing Model must name an entry of the incoming catalog; a removed built-in
    # selection never arrives in an import, so the current value stays (ADR 0132 decision 3).
    if target["writing_model"]["selected"] not in {entry["id"] for entry in target["models"]["writing"]}:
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
    else:
        raise InvalidFile("The Orchestration Spec could not be validated.")

    fields = []
    for name in _NAMES:
        before_state = current_states[name]["state"]
        after_state = "following" if canonical(target[name]) == canonical(defaults[name]) else "customized"
        # Compare content, not just the following/customized state: a customized section that
        # arrives with different content is a change even though both sides are "customized".
        same = canonical(current[name]) == canonical(target[name])
        fields.append(FieldChange(name, _LABELS[name], before_state, after_state,
                                  "unchanged" if same else "changed"))
    status = "unchanged" if all(field.change == "unchanged" for field in fields) else (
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
        result.apply = lambda: store.save_agent_config(target, replace=True)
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
