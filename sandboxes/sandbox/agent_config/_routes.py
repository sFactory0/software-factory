"""Authenticated Factory Backend routes for editing the Orchestration Spec."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
import yaml

from ._core import parse_yaml, validate_document, yaml_text
from ._core import load_default
from ._models import REGISTRY, SECTION_MODELS

router = APIRouter(prefix="/api/agent-config", tags=["agent-config"])


class YamlDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    yaml: str


class SectionsDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sections: dict
    replace: bool = False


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
    return {
        "yaml": yaml_text(document),
        "sections": sections,
        "document": document,
        "default_yaml": yaml_text(defaults),
        "default_document": defaults,
        "section_yaml": {name: yaml_text({name: value}) for name, value in document.items()},
        "default_section_yaml": {name: yaml_text({name: value}) for name, value in defaults.items()},
        # Built-in writing entries the one-time migration brought back; the dashboard shows a notice until the next models save.
        "models_reappeared": _store().get_models_reappeared(),
    }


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
    try:
        validate_document(parsed)
    except ValueError as exc:
        return _validation_errors(str(exc))
    return {"valid": True, "errors": []}


@router.put("")
def put_agent_config(payload: YamlDocument | SectionsDocument):
    if isinstance(payload, YamlDocument):
        parsed = _parse(payload.yaml)
        if isinstance(parsed, dict) and "valid" in parsed:
            raise HTTPException(400, parsed)
        try:
            document = validate_document(parsed)
            effective, sections = _store().save_agent_config(document, replace=True)
        except ValueError as exc:
            raise HTTPException(400, _validation_errors(str(exc))) from None
    else:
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
