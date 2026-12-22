"""Factory Settings API: authenticated by the parent router."""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


from sandbox.agent_config._core import resolve_writing_entry

from ._settings import (
    DEFAULT_ISSUE_IMPROVEMENT_PROMPT, DEFAULT_WORK_ON_ISSUES_TEMPLATE, ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH,
    WORK_ON_ISSUES_MAX_LENGTH, effective_default_repository,
)

settings_router = APIRouter(prefix="/api/settings", tags=["factory-settings"])


class SettingsUpdate(BaseModel):
    writing_model: str
    writing_effort: str | None = None
    default_repository: str | None = Field(default=None, max_length=150)
    # Omitted keeps the saved template, so older clients cannot erase it.
    work_on_issues_template: str | None = Field(default=None, max_length=WORK_ON_ISSUES_MAX_LENGTH)
    # Omitted keeps the saved Issue Improvement Prompt (ADR 0128).
    issue_improvement_prompt: str | None = Field(default=None, max_length=ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH)


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


def _org() -> str:
    from sandbox.env_store import resolve_gh_org
    return (resolve_gh_org() or "").strip()


def _view(store) -> dict:
    from ._catalog import writing_model_options

    saved = store.get_factory_settings()
    document, statuses = store.get_agent_config()
    org = _org()
    selected_writing = document["writing_model"]["selected"]
    writing_entry = resolve_writing_entry(document)
    return {
        "writing_model": selected_writing,
        # Set when the saved Writing Model left the catalog and the Built-in Default is in use (ADR 0235).
        "writing_model_fallback": statuses["writing_model"].get("fallback"),
        "writing_effort": (writing_entry or {}).get("effort") or document["writing_model"].get("effort"),
        "default_repository": effective_default_repository(saved, org),
        "org": org or None,
        "work_on_issues_template": document["prompts"]["work_on_issues_template"],
        "work_on_issues_default": DEFAULT_WORK_ON_ISSUES_TEMPLATE,
        "issue_improvement_prompt": document["prompts"]["issue_improvement_prompt"],
        "issue_improvement_default": DEFAULT_ISSUE_IMPROVEMENT_PROMPT,
        "updated_at": saved.updated_at,
        "options": [o.model_dump() for o in writing_model_options(os.environ, store, selected_writing)],
    }


def _validated_repository(store, raw: str | None, org: str) -> str | None:
    clean = (raw or "").strip()
    if not clean:
        return None
    from sandbox.apps._github_repos import normalize_repo_spec
    try:
        full, _, _ = normalize_repo_spec(clean, default_org=org or None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    match = next((r for r in store.get_repo_catalog().repos if r.full_name.lower() == full.lower()), None)
    if match is None:
        raise HTTPException(400, "Select a repository from the Repository Catalog; refresh it if necessary")
    return match.full_name


@settings_router.get("")
def get_settings():
    return _view(_store())


@settings_router.put("")
def put_settings(payload: SettingsUpdate):
    store = _store()
    catalog = {entry["id"]: entry for entry in store.get_agent_config()[0]["models"]["writing"]}
    if payload.writing_model not in catalog:
        raise HTTPException(400, f"Unknown Writing Model '{payload.writing_model}'")
    efforts = catalog[payload.writing_model].get("efforts") or []
    if payload.writing_effort is not None and efforts and payload.writing_effort not in efforts:
        raise HTTPException(400, f"Unknown Thinking Effort '{payload.writing_effort}' for '{payload.writing_model}'")
    repository = _validated_repository(store, payload.default_repository, _org())
    current = store.get_agent_config()[0]["prompts"]
    template = current["work_on_issues_template"] if payload.work_on_issues_template is None else payload.work_on_issues_template
    prompt = current["issue_improvement_prompt"] if payload.issue_improvement_prompt is None else payload.issue_improvement_prompt
    try:
        store.save_factory_settings(
            payload.writing_model, repository, template, prompt, writing_effort=payload.writing_effort
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return _view(store)


@settings_router.post("/apply")
def apply_settings():
    """Patch every running sandbox's T3 settings with the saved Writing Model, best-effort."""
    from ._apply import apply_to_running

    return {"results": apply_to_running(_store().get_agent_config()[0]["writing_model"]["selected"])}
