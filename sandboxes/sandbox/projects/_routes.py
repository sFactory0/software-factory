"""Read-only Factory Projects endpoints for the dashboard (ADR 0158, first slice)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from sandbox.config_store import CentralConfigStore, ConfigStoreError
from sandbox.env_store import resolve_gh_org, resolve_gh_token
from sandbox.projects._manifest import (
    ProjectManifestError,
    ProjectManifestStore,
    validate_repo_name,
)

router = APIRouter(tags=["projects"])


class ProjectFeature(BaseModel):
    id: str
    version: str
    verified_commit: str


class ProjectView(BaseModel):
    repo: str
    features: list[ProjectFeature]


def _store() -> ProjectManifestStore:
    owner, token = resolve_gh_org(), resolve_gh_token()
    if not owner or not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Central Config Store is not configured.",
        )
    return ProjectManifestStore(CentralConfigStore(owner, token))


def _view(repo: str, store: ProjectManifestStore) -> ProjectView:
    try:
        stored, manifest = store.read(repo)
    except (ConfigStoreError, ProjectManifestError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Project manifest could not be read ({type(exc).__name__}).",
        ) from None
    if stored is None or manifest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{repo}' is not connected.",
        )
    features = [
        ProjectFeature(
            id=feature_id,
            version=str(entry["version"]),
            verified_commit=str(entry["verified_commit"]),
        )
        for feature_id, entry in manifest.features.items()
    ]
    return ProjectView(repo=repo, features=features)


@router.get("/api/projects", response_model=list[ProjectView])
def list_projects() -> list[ProjectView]:
    store = _store()
    try:
        repos = store.connected_repos()
    except (ConfigStoreError, ProjectManifestError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Projects could not be listed ({type(exc).__name__}).",
        ) from None
    return [_view(repo, store) for repo in repos]


@router.get("/api/projects/{repo}", response_model=ProjectView)
def get_project(repo: str) -> ProjectView:
    try:
        clean = validate_repo_name(repo)
    except ProjectManifestError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    return _view(clean, _store())
