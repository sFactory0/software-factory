"""Helper schemas, readiness probes, and safe error formatting for `/api/projects` routes."""

from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from sandbox import host_config
from sandbox.config_store import ConfigStoreError
from sandbox.decisions import (
    DecisionBusyError,
    DecisionConflictError,
    DecisionError,
    DecisionEvidence,
    DecisionIntegrityError,
    DecisionNotFoundError,
    DecisionStateError,
    DecisionStore,
    DecisionValidationError,
    DecisionView,
    compute_text_sha256,
    to_decision_view,
)
from sandbox.env_store import resolve_gh_org, resolve_gh_token
from sandbox.projects._adoption import (
    AdoptionPlan,
    catalog_features_list,
    compose_adoption_text,
    planned_resources_summary,
    resolve_adoption_plan,
)
from sandbox.projects._manifest import ProjectManifestError, ProjectManifestStore
from sandbox.projects._provision import ProvisionError, _scrub
from sandbox.projects._record_store import (
    ProjectRecordStore,
    default_project_record_store,
)
from sandbox.projects._registry import load_registry
from sandbox.staging_env import StagingEnvError, resolve_staging_age_key


class ProjectFeature(BaseModel):
    id: str
    version: str
    verified_commit: str


class ProjectView(BaseModel):
    repo: str
    features: list[ProjectFeature]


class CatalogFeatureView(BaseModel):
    id: str
    version: str
    package: str | None = None
    requires: list[str] = Field(default_factory=list)
    detectable: bool = False
    provisionable: bool = False
    verifiable: bool = False


class DetectedServiceView(BaseModel):
    feature: str
    adopted: bool
    libraries: list[str]
    files: list[str]


class UnrecognizedLibraryView(BaseModel):
    library: str
    suggested_feature: str | None = None
    files: list[str]


class ProjectDetectionView(BaseModel):
    repository: str
    connected: bool
    default_branch: str | None = None
    commit: str | None = None
    services: list[DetectedServiceView] = Field(default_factory=list)
    adopted: list[dict[str, Any]] = Field(default_factory=list)
    stale: list[dict[str, Any]] = Field(default_factory=list)
    behind: list[dict[str, Any]] = Field(default_factory=list)
    unrecognized_libraries: list[UnrecognizedLibraryView] = Field(default_factory=list)
    legacy_entries: list[str] = Field(default_factory=list)
    unknown_entries: list[str] = Field(default_factory=list)
    feature_catalog: list[CatalogFeatureView] = Field(default_factory=list)


class ProvisionReadinessView(BaseModel):
    ready: bool
    missing: list[str] = Field(default_factory=list)


class ComparisonAreaView(BaseModel):
    area: str
    verdict: str
    reason: str


class ComparisonProposalView(BaseModel):
    id: str
    area: str
    title: str
    criterion: str
    status: str
    issue_url: str | None = None


class ComparisonView(BaseModel):
    compared_commit: str
    areas: list[ComparisonAreaView] = Field(default_factory=list)
    proposals: list[ComparisonProposalView] = Field(default_factory=list)


class ProjectEnvironmentVariableView(BaseModel):
    name: str
    masked_value: str


class ProjectEnvironmentView(BaseModel):
    name: str
    variables: list[ProjectEnvironmentVariableView] = Field(default_factory=list)
    error: str | None = None


class ProjectDetailView(BaseModel):
    repo: str
    features: list[ProjectFeature]
    feature_catalog: list[CatalogFeatureView] = Field(default_factory=list)
    decisions: list[DecisionView] = Field(default_factory=list)
    integration_apps: list[dict[str, Any]] = Field(default_factory=list)
    provision_readiness: ProvisionReadinessView
    comparison: ComparisonView | None = None
    environments: list[ProjectEnvironmentView] = Field(default_factory=list)
    vercel: dict[str, Any] | None = None


class ProjectStatusSectionView(BaseModel):
    key: str
    title: str
    source: str
    state: str
    lines: list[str] = Field(default_factory=list)
    error: str | None = None
    facts: dict[str, Any] = Field(default_factory=dict)


class ProjectStatusView(BaseModel):
    repo: str
    sections: list[ProjectStatusSectionView] = Field(default_factory=list)
    next_action: str


class ConnectProjectPayload(BaseModel):
    repo: str


class ProjectAdoptionPayload(BaseModel):
    features: list[str]
    signup_emails: list[str] = Field(default_factory=list)
    signup_open: bool | None = None
    title: str | None = None
    detection: dict[str, Any] | None = None


class PlannedResourceView(BaseModel):
    feature: str
    kind: str
    name: str
    env_keys: str


class AdoptionPreviewView(BaseModel):
    repo: str
    requested_features: list[str]
    dependencies: list[str]
    all_features: list[str]
    provisionable_features: list[str]
    unverified_features: list[str]
    signup_emails: list[str]
    signup_open: bool = True
    resources: list[PlannedResourceView]
    exact_text: str
    sha256: str


class ProjectProvisionPayload(BaseModel):
    decision_id: str
    expected_sha256: str | None = None
    overwrite: bool = False
    rotate_auth_secret: bool = False


class ProjectResourceOutcomeView(BaseModel):
    feature: str
    kind: str
    name: str
    created: bool


class ProjectProvisionView(BaseModel):
    repo: str
    decision_id: str
    confirmed_features: list[str]
    resource_plane_project: str
    resources: list[ProjectResourceOutcomeView] = Field(default_factory=list)
    added_keys: list[str] = Field(default_factory=list)
    kept_keys: list[str] = Field(default_factory=list)
    replaced_keys: list[str] = Field(default_factory=list)
    wrote_staging_env: bool


class ProjectIntegrationLaunchPayload(BaseModel):
    decision_id: str
    branch: str | None = None
    profile: str | None = None
    sandbox_id: str | None = None
    provider: str | None = None
    model: str | None = None
    thought_level: str | None = None


def resolve_github_context() -> tuple[str, str, ProjectRecordStore]:
    owner, token = resolve_gh_org(), resolve_gh_token()
    if not owner or not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub access is not configured.",
        )
    return owner, token, default_project_record_store()


def build_project_view(repo: str, store: ProjectManifestStore) -> ProjectView:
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


def probe_provision_readiness() -> ProvisionReadinessView:
    missing: list[str] = []
    admin_token = host_config.resource_plane_token(
        lambda: (
            os.environ.get("RESOURCE_PLANE_ADMIN_TOKEN")
            or os.environ.get("RESOURCE_PLANE_TOKEN")
            or os.environ.get("DB_HOST_TOKEN")
        )
    )
    if not admin_token or not admin_token.strip():
        missing.append("resource_plane_admin_token")
    try:
        resolve_staging_age_key()
    except StagingEnvError:
        missing.append("staging_age_private_key")
    return ProvisionReadinessView(ready=not missing, missing=missing)


def adoption_evidence_from_detection(
    detection: dict[str, Any] | None,
) -> list[DecisionEvidence]:
    if not isinstance(detection, dict):
        return []
    evidence: list[DecisionEvidence] = []
    branch = detection.get("default_branch")
    commit = detection.get("commit")
    if branch or commit:
        evidence.append(
            DecisionEvidence(
                label=f"Scanned {branch or 'default'}",
                detail=f"Commit {str(commit or '')[:12]}" if commit else None,
            )
        )
    for svc in detection.get("services") or ():
        if not isinstance(svc, dict) or not svc.get("feature"):
            continue
        libs = ", ".join(str(lib) for lib in (svc.get("libraries") or ()))
        files = [str(f) for f in (svc.get("files") or ())]
        preview = ", ".join(files[:3]) + (f" (+{len(files) - 3} more)" if len(files) > 3 else "")
        evidence.append(
            DecisionEvidence(
                label=f"Detected {svc['feature']}",
                detail=f"{libs} in {preview}" if libs or preview else None,
            )
        )
    return evidence


def build_adoption_preview(
    *,
    owner: str,
    repo: str,
    manifest_features: dict[str, Any],
    payload: ProjectAdoptionPayload,
) -> tuple[AdoptionPlan, str, str, list[dict[str, str]]]:
    registry = load_registry()
    plan = resolve_adoption_plan(
        repo,
        payload.features,
        registry,
        already_adopted=manifest_features,
        signup_emails=payload.signup_emails,
    )
    exact_text = compose_adoption_text(
        owner=owner,
        plan=plan,
        registry=registry,
        detection=payload.detection,
        signup_open=payload.signup_open,
    )
    sha = compute_text_sha256(exact_text)
    resources = planned_resources_summary(plan)
    return plan, exact_text, sha, resources


def catalog_views() -> list[CatalogFeatureView]:
    return [CatalogFeatureView(**entry) for entry in catalog_features_list(load_registry())]


def http_for_project_error(exc: Exception, *, secret_values: tuple[str, ...] = ()) -> HTTPException:
    detail = _scrub(str(exc), secret_values)
    if isinstance(exc, DecisionNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    if isinstance(exc, (DecisionIntegrityError, DecisionStateError, DecisionConflictError)):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    if isinstance(exc, (DecisionBusyError, StagingEnvError)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
    if isinstance(exc, (DecisionValidationError, DecisionError, ProjectManifestError, ValueError)):
        lowered = detail.lower()
        if "admin token is not saved" in lowered or "missing db-host" in lowered or "staging key is missing" in lowered:
            return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    if isinstance(exc, ProvisionError):
        lowered = detail.lower()
        if "resource plane step failed" in lowered or "changed while" in lowered:
            return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    if isinstance(exc, ConfigStoreError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Project Store request failed ({type(exc).__name__}).",
        )
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=detail or "Project action failed.",
    )


def matching_integration_apps(coordinator: Any, repo: str) -> list[dict[str, Any]]:
    apps = coordinator.list_apps_with_status()
    out = [
        app.model_dump()
        for app in apps
        if app.decision_id and app.repo and app.repo.rsplit("/", 1)[-1].casefold() == repo.casefold()
    ]
    out.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return out


def decision_views_for_repo(decisions: DecisionStore, repo: str) -> list[DecisionView]:
    return [to_decision_view(item) for item in decisions.list_all(repo=repo)]
