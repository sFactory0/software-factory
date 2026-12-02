"""Factory Settings API: authenticated by the parent router."""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from shared.writing_model import ENTRIES

from ._settings import (
    DEFAULT_ISSUE_IMPROVEMENT_PROMPT, DEFAULT_WORK_ON_ISSUES_TEMPLATE, ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH,
    WORK_ON_ISSUES_MAX_LENGTH, effective_default_repository, effective_issue_improvement_prompt,
    effective_work_on_issues_template, normalized_work_on_issues_template, normalized_issue_improvement_prompt,
)

settings_router = APIRouter(prefix="/api/settings", tags=["factory-settings"])


class SettingsUpdate(BaseModel):
    writing_model: str
    default_repository: str | None = Field(default=None, max_length=150)
    # Omitted keeps the saved template, so older clients cannot erase it.
    work_on_issues_template: str | None = Field(default=None, max_length=WORK_ON_ISSUES_MAX_LENGTH)
    # Omitted keeps the saved Issue Improvement Prompt (ADR 0128).
    issue_improvement_prompt: str | None = Field(default=None, max_length=ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH)


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


def _org(store) -> str:
    from sandbox.env_store import resolve_gh_org
    return (store.get_repo_catalog().org or resolve_gh_org() or "").strip()


def _view(store) -> dict:
    from ._catalog import writing_model_options

    saved = store.get_factory_settings()
    org = _org(store)
    return {
        "writing_model": saved.writing_model,
        "default_repository": effective_default_repository(saved, org),
        "org": org or None,
        "work_on_issues_template": effective_work_on_issues_template(saved),
        "work_on_issues_default": DEFAULT_WORK_ON_ISSUES_TEMPLATE,
        "issue_improvement_prompt": effective_issue_improvement_prompt(saved),
        "issue_improvement_default": DEFAULT_ISSUE_IMPROVEMENT_PROMPT,
        "updated_at": saved.updated_at,
        "options": [o.model_dump() for o in writing_model_options(os.environ, store, saved.writing_model)],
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
    if payload.writing_model not in ENTRIES:
        raise HTTPException(400, f"Unknown Writing Model '{payload.writing_model}'")
    repository = _validated_repository(store, payload.default_repository, _org(store))
    saved = store.get_factory_settings()
    template = saved.work_on_issues_template if payload.work_on_issues_template is None else payload.work_on_issues_template
    prompt = saved.issue_improvement_prompt if payload.issue_improvement_prompt is None else payload.issue_improvement_prompt
    try:
        store.save_factory_settings(payload.writing_model, repository, template, prompt)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return _view(store)


class SettingsPatch(SettingsUpdate):
    writing_model: str | None = None


@settings_router.patch("")
def patch_settings(payload: SettingsPatch):
    """Update only submitted fields, atomically preserving other categories' settings."""
    store = _store()
    changes = {}
    if "writing_model" in payload.model_fields_set:
        if payload.writing_model not in ENTRIES:
            raise HTTPException(400, "Unknown Writing Model")
        changes["writing_model"] = payload.writing_model
    if "default_repository" in payload.model_fields_set:
        changes["default_repository"] = _validated_repository(store, payload.default_repository, _org(store))
        changes["default_repository_set"] = True
    try:
        if payload.work_on_issues_template is not None:
            changes["work_on_issues_template"] = normalized_work_on_issues_template(payload.work_on_issues_template)
        if payload.issue_improvement_prompt is not None:
            changes["issue_improvement_prompt"] = normalized_issue_improvement_prompt(payload.issue_improvement_prompt)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if not changes:
        raise HTTPException(400, "Submit at least one setting")
    store.modify_factory_settings(lambda current: current.model_copy(update=changes))
    return _view(store)


@settings_router.post("/apply")
def apply_settings():
    """Patch every running sandbox's T3 settings with the saved Writing Model, best-effort."""
    from ._apply import apply_to_running

    return {"results": apply_to_running(_store().get_factory_settings().writing_model)}
