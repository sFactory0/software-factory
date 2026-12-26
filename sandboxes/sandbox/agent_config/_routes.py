"""Authenticated Factory Backend routes for editing the Orchestration Spec."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
import yaml

from ._core import parse_yaml, raw_view, read_raw_document, refuse_writing_save, yaml_text
from ._core import load_default, writing_delta_from
from ._models import REGISTRY, SECTION_MODELS

router = APIRouter(prefix="/api/agent-config", tags=["agent-config"])


class YamlDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    yaml: str
    # The writing_base_hash the editor loaded. A catalog save from an older view would hide built-ins or overwrite a newer delta.
    base_writing_hash: str | None = None


class SectionsDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sections: dict
    replace: bool = False
    base_writing_hash: str | None = None


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


def _parse(text: str):
    try:
        return parse_yaml(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f"document:{mark.line + 1}:{mark.column + 1}" if mark else "document"
        return _raise_validation(location, str(exc))


def _raise_validation(path: str, message: str):
    return {"valid": False, "errors": [{"section": path.split(".", 1)[0], "path": path, "message": message}]}


def _validation_errors(message: str):
    errors = []
    for line in message.splitlines():
        path, _, detail = line.partition(": ")
        section = path.split(".", 1)[0]
        errors.append({"section": section, "path": path, "message": detail or line})
    return {"valid": False, "errors": errors}


def _response(document, sections):
    """Keep the original response contract and add editor-friendly structured data."""
    defaults = load_default()
    store = _store()
    # The raw YAML carries models.writing as the stored delta (#716 Q2); the Built-in Default's delta is empty.
    empty_delta = {"overrides": [], "additions": [], "hidden": []}
    return {
        "yaml": yaml_text(raw_view(document, store.get_writing_delta())),
        "sections": sections,
        "document": document,
        "default_yaml": yaml_text(raw_view(defaults, empty_delta)),
        "default_document": defaults,
        "section_yaml": {name: yaml_text({name: value}) for name, value in document.items()},
        "default_section_yaml": {name: yaml_text({name: value}) for name, value in defaults.items()},
        # Built-in writing entries the one-time migration brought back; the dashboard shows a notice until the next models save.
        "models_reappeared": store.get_models_reappeared(),
        # Sent back on a Writing Model catalog save so a stale view is refused (409) instead of hiding or overwriting entries.
        "writing_base_hash": store.get_writing_base_hash(),
        # Stored additions that a later Built-in Default made built-in; the merge turns each into an override.
        "writing_shadowed_additions": store.get_shadowed_writing_additions(),
    }


def _saved_writing_selection() -> str | None:
    section = _store().get_saved_writing_model()
    return None if section is None else section.get("selected")


def _is_full_catalog(sections: dict) -> bool:
    """A save that sends the whole models.writing list, which implies a hide for each built-in ID it leaves out."""
    models = sections.get("models")
    return isinstance(models, dict) and isinstance(models.get("writing"), list)


def _refuse_stale_catalog(base_writing_hash: str | None) -> None:
    """A Writing Model catalog save must name the catalog it was edited against (ADR 0235 decision 2).

    The base covers the built-in catalog and the stored delta. Validation reports these refusals as data, with the same wording.
    """
    if base_writing_hash is None:
        raise HTTPException(
            428,
            "A Writing Model catalog save must send writing_base_hash from the view it edited. "
            "Reload the Orchestration Spec and save again.",
        )
    if base_writing_hash != _store().get_writing_base_hash():
        raise HTTPException(
            409,
            "The Writing Model catalog changed since this view was loaded, so saving it would overwrite that change. "
            "Reload the page to review the catalog, then make the change again.",
        )


@router.get("")
def get_agent_config():
    document, sections = _store().get_agent_config()
    return _response(document, sections)


@router.get("/schema")
def get_schema():
    return {"sections": [{
        "name": section.name, "title": section.title, "description": section.description,
        "schema": SECTION_MODELS[section.name].model_json_schema(),
    } for section in REGISTRY]}


@router.post("/validate")
def validate_agent_config(payload: YamlDocument):
    parsed = _parse(payload.yaml)
    if isinstance(parsed, dict) and "valid" in parsed:
        return parsed
    defaults = load_default()
    try:
        document, delta = read_raw_document(parsed, defaults)
        # The same refusals a save applies, in the same order, so a document that validates here is never refused by PUT (ADR 0235 decision 6).
        _refuse_stale_catalog(payload.base_writing_hash)
        hidden = delta["hidden"] if delta is not None else writing_delta_from(
            document["models"]["writing"], defaults["models"]["writing"]
        )["hidden"]
        refuse_writing_save(
            document, hidden, defaults["writing_model"]["selected"], _saved_writing_selection(), carries_saved_selection=True,
        )
    except ValueError as exc:
        return _validation_errors(str(exc))
    except HTTPException as exc:
        # The stale or missing base is a refusal PUT gives too: reported as data at 200, with PUT's wording.
        return _raise_validation("models.writing", exc.detail)
    return {"valid": True, "errors": []}


@router.put("")
def put_agent_config(payload: YamlDocument | SectionsDocument):
    if isinstance(payload, YamlDocument):
        parsed = _parse(payload.yaml)
        if isinstance(parsed, dict) and "valid" in parsed:
            raise HTTPException(400, parsed)
        try:
            document, delta = read_raw_document(parsed, load_default())
        except ValueError as exc:
            raise HTTPException(400, _validation_errors(str(exc))) from None
        # A raw document always carries models.writing, as a stored delta or a full list, so both must name their base.
        _refuse_stale_catalog(payload.base_writing_hash)
        try:
            effective, sections = _store().save_agent_config(document, replace=True, writing_delta=delta)
        except ValueError as exc:
            raise HTTPException(400, _validation_errors(str(exc))) from None
    else:
        if _is_full_catalog(payload.sections):
            _refuse_stale_catalog(payload.base_writing_hash)
        try:
            effective, sections = _store().save_agent_config(payload.sections, replace=payload.replace)
        except ValueError as exc:
            raise HTTPException(400, _validation_errors(str(exc))) from None
    return _response(effective, sections)


@router.post("/sections/{name}/reset")
def reset_agent_config_section(name: str):
    if name not in SECTION_MODELS:
        raise HTTPException(404, f"Unknown section '{name}'")
    _store().reset_agent_config_section(name)
    effective, sections = _store().get_agent_config()
    return _response(effective, sections)


@router.post("/sections/{name}/keep")
def keep_agent_config_section(name: str):
    """Keep a Customized Section while acknowledging the current Built-in Default."""
    if name not in SECTION_MODELS:
        raise HTTPException(404, f"Unknown section '{name}'")
    _store().keep_agent_config_section(name)
    effective, sections = _store().get_agent_config()
    return _response(effective, sections)


@router.post("/apply")
def apply_agent_config():
    """Explicitly apply the saved effective spec to each running Development Sandbox."""
    from ._apply import apply_to_running

    return {"results": apply_to_running(_store().get_agent_config()[0])}
