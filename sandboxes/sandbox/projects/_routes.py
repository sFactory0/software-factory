"""Factory Projects endpoints for listing, connecting, detecting, confirming, provisioning, and launching Step-4 integration (ADR 0138, ADR 0158)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status

from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.apps import _routes as apps_routes
from sandbox.apps._hosting import SandboxChoiceError
from sandbox.apps._models import CreateAppPayload
from sandbox.apps._store import get_default_store
from sandbox.config_store import ConfigStoreError
from sandbox.decisions import DecisionError, DecisionStore, to_decision_view
from sandbox.launch_options import factory_tooling_defaults
from sandbox.projects._adoption import build_integration_prompt
from sandbox.projects._checkout import fetch_default_branch_checkout
from sandbox.projects._commands import detect_project
from sandbox.projects._detect import report_as_dict
from sandbox.projects._environments import project_environments
from sandbox.projects._github import ProjectGitHubError, get_default_branch_revision
from sandbox.projects._manifest import ProjectManifestError, ProjectManifestStore, validate_repo_name
from sandbox.projects._provision import PROVISIONABLE_FEATURES, ProvisionError, provision_project
from sandbox.projects._record_store import default_project_record_store
from sandbox.projects._comparison_store import ComparisonStore
from sandbox.projects._comparison import ComparisonError
from sandbox.projects._registry import load_registry
from sandbox.projects._status import host_status
from sandbox.projects._route_helpers import (
    ComparisonAreaView,
    ComparisonProposalView,
    ComparisonView,
    AdoptionPreviewView,
    ConnectProjectPayload,
    DetectedServiceView,
    PlannedResourceView,
    ProjectAdoptionPayload,
    ProjectDetailView,
    ProjectDetectionView,
    ProjectIntegrationLaunchPayload,
    ProjectProvisionPayload,
    ProjectProvisionView,
    ProjectResourceOutcomeView,
    ProjectStatusSectionView,
    ProjectStatusView,
    ProjectView,
    UnrecognizedLibraryView,
    adoption_evidence_from_detection,
    build_adoption_preview,
    build_project_view,
    catalog_views,
    decision_views_for_repo,
    http_for_project_error,
    matching_integration_apps,
    probe_provision_readiness,
    resolve_github_context,
)
from sandbox.apps._github_repos import normalize_repo_spec
from sandbox.staging_env import StagingEnvError

router = APIRouter(tags=["projects"])


def _store() -> ProjectManifestStore:
    return ProjectManifestStore(default_project_record_store())


def _contexts() -> tuple[str, str, ProjectManifestStore, DecisionStore]:
    owner, token, _ = resolve_github_context()
    return (
        owner,
        token,
        ProjectManifestStore(default_project_record_store()),
        DecisionStore(get_default_store().database),
    )


def _detect_revision(owner: str, repo: str, token: str):
    return get_default_branch_revision(owner, repo, token)


def _fetch_checkout(owner: str, repo: str, token: str, commit: str, dest: Path):
    return fetch_default_branch_checkout(owner, repo, commit, token, dest)


def _run_provision(*args, **kwargs):
    return provision_project(*args, **kwargs)


def _clean_repo(repo: str) -> str:
    try:
        return validate_repo_name(repo)
    except ProjectManifestError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None


def _http_for_github_error(exc: ProjectGitHubError) -> HTTPException:
    msg = str(exc)
    code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_502_BAD_GATEWAY
    return HTTPException(status_code=code, detail=msg)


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
    return [build_project_view(repo, store) for repo in repos]


@router.post("/api/projects/connect", response_model=ProjectView)
def connect_project(payload: ConnectProjectPayload) -> ProjectView:
    owner, token, manifests, _ = _contexts()
    try:
        _, parsed_owner, bare_repo = normalize_repo_spec(payload.repo, default_org=owner)
        if parsed_owner.casefold() != owner.casefold():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Repository '{parsed_owner}/{bare_repo}' is outside configured organization '{owner}'.",
            )
        clean = validate_repo_name(bare_repo)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    try:
        _detect_revision(owner, clean, token)
        manifests.register(clean)
    except ProjectGitHubError as exc:
        raise _http_for_github_error(exc) from None
    except (ConfigStoreError, ProjectManifestError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None
    return build_project_view(clean, manifests)


@router.get("/api/projects/{repo}", response_model=ProjectView)
def get_project(repo: str) -> ProjectView:
    return build_project_view(_clean_repo(repo), _store())


@router.get("/api/projects/{repo}/status", response_model=ProjectStatusView)
def get_project_status(repo: str) -> ProjectStatusView:
    """The host-visible half of `projects status`: instructions, records, GitHub head and deployment health."""
    clean = _clean_repo(repo)
    manifests = _store()
    owner = token = ""
    try:
        owner, token, _ = resolve_github_context()
    except HTTPException:
        pass
    base_domain = os.environ.get("APPS_BASE_DOMAIN")
    if not base_domain:
        env_file = resolve_factory_root() / ".env"
        if env_file.is_file():
            try:
                base_domain = parse_env_file(env_file).get("APPS_BASE_DOMAIN")
            except OSError:
                base_domain = None
    report = host_status(clean, manifests, owner=owner, token=token, base_domain=base_domain,
                         vercel_view=_vercel_hosting(clean, manifests.store) if hasattr(manifests, "store") else None)
    return ProjectStatusView(
        repo=clean,
        sections=[
            ProjectStatusSectionView(
                key=section.key, title=section.title, source=section.source, state=section.state,
                lines=list(section.lines), error=section.error, facts=section.facts,
            )
            for section in report.sections
        ],
        next_action=report.next_action,
    )


@router.get("/api/projects/{repo}/detail", response_model=ProjectDetailView)
def get_project_detail(repo: str) -> ProjectDetailView:
    clean = _clean_repo(repo)
    manifests = _store()
    decisions = DecisionStore(get_default_store().database)
    token = ""
    project = build_project_view(clean, manifests)
    try:
        project_decisions = decision_views_for_repo(decisions, clean)
    except (ConfigStoreError, DecisionError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None
    comparison = None
    try:
        _, stored = ComparisonStore(manifests.store).read(clean)
        if stored is not None:
            report = stored.view()
            comparison = ComparisonView(
                compared_commit=report.compared_commit,
                areas=[ComparisonAreaView(area=a.area, verdict=a.verdict, reason=a.reason) for a in report.areas],
                proposals=[
                    ComparisonProposalView(
                        id=p.id, area=p.area, title=p.title, criterion=p.criterion,
                        status=p.status, issue_url=p.issue_url,
                    )
                    for p in report.proposals
                ],
            )
    except (ConfigStoreError, ComparisonError):
        comparison = None
    coordinator = apps_routes.get_coordinator()
    return ProjectDetailView(
        repo=project.repo,
        features=project.features,
        feature_catalog=catalog_views(),
        decisions=project_decisions,
        integration_apps=matching_integration_apps(coordinator, clean),
        provision_readiness=probe_provision_readiness(),
        comparison=comparison,
        environments=project_environments(clean, manifests.store),
        vercel=_vercel_hosting(clean),
    )


def _vercel_hosting(repo: str, records: Any = None) -> dict[str, Any] | None:
    """The stored Vercel link and its latest deployment; never calls Vercel while the page loads."""
    try:
        from sandbox.apps._store import get_default_store
        from sandbox.projects._record_store import default_project_record_store
        from sandbox.vercel import VercelHostingStore, VercelService, VercelStore

        service = VercelService(
            VercelStore(get_default_store().database),
            VercelHostingStore(records or default_project_record_store()),
        )
        return service.hosting_view(repo)
    except Exception:  # noqa: BLE001 - a hosting record problem must not hide the rest of the project
        return None


@router.post("/api/projects/{repo}/detect", response_model=ProjectDetectionView)
def detect_project_features(repo: str) -> ProjectDetectionView:
    clean = _clean_repo(repo)
    owner, token, manifests, _ = _contexts()
    registry = load_registry()
    try:
        revision = _detect_revision(owner, clean, token)
        report = detect_project(
            owner=owner,
            repo=clean,
            revision=revision,
            manifests=manifests,
            registry=registry,
            fetch=lambda commit, dest: _fetch_checkout(owner, clean, token, commit, dest),
        )
    except ProjectGitHubError as exc:
        raise _http_for_github_error(exc) from None
    except (ConfigStoreError, ProjectManifestError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None
    data = report_as_dict(report)
    return ProjectDetectionView(
        **{
            **data,
            "services": [DetectedServiceView(**svc) for svc in data["services"]],
            "unrecognized_libraries": [UnrecognizedLibraryView(**item) for item in data["unrecognized_libraries"]],
            "feature_catalog": catalog_views(),
        }
    )


@router.post("/api/projects/{repo}/decisions/preview", response_model=AdoptionPreviewView)
def preview_project_adoption_decision(repo: str, payload: ProjectAdoptionPayload) -> AdoptionPreviewView:
    clean = _clean_repo(repo)
    owner, token, manifests, _ = _contexts()
    try:
        stored, manifest = manifests.read(clean)
        if stored is None or manifest is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project '{clean}' is not connected.")
        plan, exact_text, sha, resources = build_adoption_preview(
            owner=owner, repo=clean, manifest_features=manifest.features, payload=payload,
        )
    except HTTPException:
        raise
    except (ConfigStoreError, ProjectManifestError, ValueError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None
    return AdoptionPreviewView(
        repo=clean,
        requested_features=list(plan.requested_features),
        dependencies=list(plan.dependencies),
        all_features=list(plan.all_features),
        provisionable_features=list(plan.provisionable_features),
        unverified_features=list(plan.unverified_features),
        signup_emails=list(plan.signup_emails),
        resources=[PlannedResourceView(**item) for item in resources],
        exact_text=exact_text,
        sha256=sha,
    )


@router.post("/api/projects/{repo}/decisions", status_code=status.HTTP_201_CREATED)
def create_project_adoption_decision(repo: str, payload: ProjectAdoptionPayload):
    clean = _clean_repo(repo)
    owner, token, manifests, decisions = _contexts()
    try:
        stored, manifest = manifests.read(clean)
        if stored is None or manifest is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project '{clean}' is not connected.")
        plan, exact_text, _, resources = build_adoption_preview(
            owner=owner, repo=clean, manifest_features=manifest.features, payload=payload,
        )
        signup_closed = payload.signup_open is False or (
            payload.signup_open is None and bool(payload.signup_emails)
        )
        details: dict[str, Any] = {
            "features": list(plan.all_features),
            "requested_features": list(plan.requested_features),
            "dependencies": list(plan.dependencies),
            "provisionable_features": list(plan.provisionable_features),
            "signup_emails": list(plan.signup_emails),
            "signup_open": not signup_closed,
            "resources": resources,
        }
        if isinstance(payload.detection, dict):
            if payload.detection.get("default_branch"):
                details["default_branch"] = str(payload.detection["default_branch"])
            if payload.detection.get("commit"):
                details["commit"] = str(payload.detection["commit"])
        created = decisions.create(
            kind="project-feature-adoption",
            subject=clean,
            repo=clean,
            title=payload.title or f"Adopt Factory Features for {clean}",
            exact_text=exact_text,
            evidence=adoption_evidence_from_detection(payload.detection),
            details=details,
            known_secrets=(token,),
        )
        return to_decision_view(created)
    except HTTPException:
        raise
    except (ConfigStoreError, DecisionError, ProjectManifestError, ValueError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None


@router.post("/api/projects/{repo}/provision", response_model=ProjectProvisionView)
def provision_project_from_decision(repo: str, payload: ProjectProvisionPayload) -> ProjectProvisionView:
    clean = _clean_repo(repo)
    owner, token, manifests, decisions = _contexts()
    try:
        stored, manifest = manifests.read(clean)
        if stored is None or manifest is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project '{clean}' is not connected.")
        decision = decisions.require_approved(
            payload.decision_id,
            expected_kind="project-feature-adoption",
            expected_repo=clean,
            expected_sha256=payload.expected_sha256,
        )
        data = decision.answer or decision.details or {}
        confirmed = [str(f).strip() for f in (data.get("features") or ()) if str(f).strip()]
        emails = [str(e).strip() for e in (data.get("signup_emails") or ()) if str(e).strip()]
        signup_open = data.get("signup_open")
        if signup_open is None:
            signup_open = not bool(emails)
        plan_features = [f for f in confirmed if f in PROVISIONABLE_FEATURES]
        if not plan_features:
            return ProjectProvisionView(
                repo=clean,
                decision_id=decision.id,
                confirmed_features=confirmed,
                resource_plane_project=clean,
                wrote_staging_env=False,
            )
        report = _run_provision(
            clean,
            plan_features,
            owner=owner,
            token=token,
            signup_emails=emails,
            signup_open=signup_open,
            overwrite=payload.overwrite,
            rotate_auth_secret=payload.rotate_auth_secret,
            store=default_project_record_store(),
            manifests=manifests,
        )
        return ProjectProvisionView(
            repo=report.repo,
            decision_id=decision.id,
            confirmed_features=confirmed,
            resource_plane_project=report.resource_plane_project,
            resources=[
                ProjectResourceOutcomeView(feature=r.feature, kind=r.kind, name=r.name, created=r.created)
                for r in report.resources
            ],
            added_keys=list(report.merge.added),
            kept_keys=list(report.merge.kept),
            replaced_keys=list(report.merge.replaced),
            wrote_staging_env=report.wrote_staging_env,
        )
    except HTTPException:
        raise
    except (ConfigStoreError, DecisionError, ProjectManifestError, ProvisionError, StagingEnvError, ValueError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None


@router.post("/api/projects/{repo}/launch-integration", status_code=status.HTTP_202_ACCEPTED)
def launch_project_integration(repo: str, payload: ProjectIntegrationLaunchPayload) -> dict[str, Any]:
    clean = _clean_repo(repo)
    owner, token, manifests, decisions = _contexts()
    try:
        stored, manifest = manifests.read(clean)
        if stored is None or manifest is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project '{clean}' is not connected.")
        decision = decisions.require_approved(
            payload.decision_id,
            expected_kind="project-feature-adoption",
            expected_repo=clean,
        )
        data = decision.answer or decision.details or {}
        confirmed = [str(f).strip() for f in (data.get("features") or ()) if str(f).strip()]
        if not confirmed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Decision '{decision.id}' lists no features to integrate.",
            )
        registry = load_registry()
        prompt = build_integration_prompt(
            owner=owner,
            repo=clean,
            features=confirmed,
            registry=registry,
            decision_id=decision.id,
        )
        create_kwargs: dict[str, Any] = {
            "repo": f"{owner}/{clean}",
            "branch": payload.branch,
            "prompt": prompt,
            "name": f"connect-{clean}",
            "web_app": False,
            "grill_with_docs": False,
            "vm": True,
            "no_cloudflare": True,
            "decision_id": decision.id,
            **factory_tooling_defaults(clean),
        }
        for key in ("profile", "sandbox_id", "provider", "model", "thought_level"):
            val = getattr(payload, key)
            if val is not None:
                create_kwargs[key] = val
        coordinator = apps_routes.get_coordinator()
        app, launch = coordinator.create_and_dispatch(
            CreateAppPayload(**create_kwargs),
            dispatch_fn=lambda req_id: apps_routes._dispatch_launch(req_id, coordinator),
        )
        return apps_routes._launch_accepted_payload(app, launch)
    except HTTPException:
        raise
    except SandboxChoiceError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (ConfigStoreError, DecisionError, ProjectManifestError, ValueError) as exc:
        raise http_for_project_error(exc, secret_values=(token,)) from None
