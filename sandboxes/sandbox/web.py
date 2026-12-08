"""Web API routes and router for Factory Backend.

Provides REST endpoints for inspecting and terminating sandboxes, capturing
and listing filesystem snapshots, launching from snapshots, Factory Apps, and
Scratchpad workflows across Modal workspace profiles. Hosted on the Factory Host
in `/opt/sandbox-dashboard` and consumed by the Next.js dashboard and CLI.
"""

from __future__ import annotations

import json
import logging
import os
import queue
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from sandbox import _outcomes
from sandbox._auth import check_authentication
from sandbox._host_routes import host_router
from sandbox.apps import apps_router
from sandbox.apps._sandbox_listing import enrich_sandbox_listing
from sandbox.apps._store import get_default_store
from sandbox.costs import costs_router
from sandbox.billing import billing_router
from sandbox.deployments._api import router as dashboard_deploy_router
from sandbox.deployments._admission import MaintenanceMiddleware, enabled as maintenance_tracking, start_background
from sandbox.docs_deploy import docs_deploy_router
from sandbox.drive_backup import create_router as create_drive_backup_router
from sandbox.config import (
    DEFAULT_METRO_PORT,
    DEFAULT_SNAPSHOT_TIMEOUT,
    DEFAULT_XFCE_PORT,
)
from sandbox.core import (
    LaunchRequest,
    LaunchResponse,
    SnapshotResponse,
)
from sandbox.launch_options import build_snapshot_launch_request, factory_tooling_defaults, launch_values
from sandbox.profile_pool import SandboxProfilesPreview, Scope
from sandbox.lifecycle import get_sandboxes, terminate_sandbox
from sandbox.profiles import get_available_profiles, get_client_for_profile
from sandbox.provenance import resolve_host_software_factory_provenance
from sandbox.scratchpad import scratchpad_router
from sandbox.issues import issue_router
from sandbox.providers import pool_ids, router as providers_router
from sandbox.launch_options import launch_options_router
from sandbox.decisions import decisions_router
from sandbox.projects._routes import router as projects_router
from sandbox.quotas import quota_router
from sandbox.writing_model import settings_router
from sandbox.codex_login import login_router
from sandbox.claude_login import login_router as claude_login_router
from sandbox.antigravity import router as antigravity_router
from sandbox.opencode import router as opencode_router
from sandbox.host_config import modal_profiles_router, router as host_config_router
from sandbox.settings_transfer import router as settings_transfer_router
from sandbox.credentials_transfer import router as credentials_transfer_router
from sandbox.t3_pairing import host_t3_router, t3_pairing_router
from sandbox.t3_connect import create_router as create_t3_connect_router, auto_link_launch
from sandbox.device_signins import create_router as create_device_signins_router
from sandbox.snapshots import (
    delete_snapshot,
    list_snapshots,
    record_snapshot,
    snapshot_summary_view,
)
from sandbox.automation_runtime._integration import host_signin_store, make_service
from sandbox.automations import create_router as create_automations_router
from sandbox.issue_workspace import IssueWorkspaceService, IssueWorkspaceStore, create_router as create_issue_workspace_router
from sandbox.host_signins import create_router as create_host_signins_router

logger = logging.getLogger(__name__)


router = APIRouter(dependencies=[Depends(check_authentication)])
codex_router = APIRouter()
claude_router = APIRouter()


def _read_provider_profile_statuses(
    request: Request,
    *,
    label: str,
    module_name: str,
) -> list[dict]:
    from importlib import import_module

    module = import_module(module_name)
    header = request.headers.get("Authorization", "")
    try:
        if not header.startswith("Bearer "):
            raise ValueError("Missing bearer token")
        profile = module.decode_status_access(header[7:], module.ADAPTER.status_secret())
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid {label} profile status credential") from exc

    prefix = module.ADAPTER.prefix()
    client = get_client_for_profile(profile) if profile else None
    return [entry.status() for entry in module.list_profiles(prefix, client)]


@codex_router.get("/api/codex/profiles")
def api_codex_profiles(request: Request) -> list[dict]:
    return _read_provider_profile_statuses(
        request,
        label="Codex",
        module_name="sandbox.codex_profiles",
    )


@claude_router.get("/api/claude/profiles")
def api_claude_profiles(request: Request) -> list[dict]:
    return _read_provider_profile_statuses(
        request,
        label="Claude",
        module_name="sandbox.claude_profiles",
    )



class SnapshotCreatePayload(BaseModel):
    name: str = ""
    ttl_days: int = 30
    terminate: bool = False
    profile: str | None = None
    timeout: int = DEFAULT_SNAPSHOT_TIMEOUT


class SnapshotLaunchPayload(BaseModel):
    name: str = "resumed-sandbox"
    vm: bool = False
    memory: int | None = None
    no_cloudflare: bool = False
    modal: bool = False
    sops: bool = False
    profile: str | None = None
    react_native: bool = False
    metro_port: int = DEFAULT_METRO_PORT
    xfce: bool = False
    xfce_port: int = DEFAULT_XFCE_PORT
    xfce_password: str | None = None
    testing: bool = False
    full_clone: bool = False


class FreshSandboxLaunchPayload(BaseModel):
    profile_preview: SandboxProfilesPreview | None = None
    mode: str = "repo"
    repo: str | None = None
    github_branch: str = "main"
    testing: bool = False
    full_clone: bool = False
    name: str | None = None
    profile: str | None = None
    vm: bool = True
    memory: int | None = 1
    no_cloudflare: bool = False
    t3_connect: bool = True
    modal: bool = False
    sops: bool = False
    react_native: bool = False
    metro_port: int = DEFAULT_METRO_PORT
    xfce: bool = False
    xfce_port: int = DEFAULT_XFCE_PORT
    xfce_password: str | None = None


@router.get("/api/sandboxes/launch-profiles", response_model=SandboxProfilesPreview)
def api_preview_launch_profiles(response: Response, profile: str | None = None):
    """Preview both provider selections without reserving profiles. Never cache availability."""
    response.headers["Cache-Control"] = "no-store"
    try:
        store = get_default_store()
        scope = Scope(profile=profile)
        return SandboxProfilesPreview(**{provider: store.profile_pool(provider).preview_for_sandbox(scope)
                                         for provider in pool_ids()})
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except Exception:
        raise HTTPException(503, "Profile preview is unavailable. Refresh profiles before launching.") from None


@router.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """Returns 204 No Content for favicon to prevent browser 404 logs."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/version", response_model=dict[str, Any])
def api_get_version() -> dict[str, Any]:
    """Returns software-factory Git deployment provenance and version metadata."""
    prov = resolve_host_software_factory_provenance()
    return {
        "commit": prov.get("SOFTWARE_FACTORY_COMMIT", "unknown"),
        "commit_short": prov.get("SOFTWARE_FACTORY_COMMIT_SHORT", "unknown"),
        "ref": prov.get("SOFTWARE_FACTORY_REF", "unknown"),
        "dirty": prov.get("SOFTWARE_FACTORY_DIRTY") == "1",
        "maintenance_tracking": maintenance_tracking(),
    }


@router.get("/api/profiles", response_model=list[dict[str, Any]])
def api_list_profiles() -> list[dict[str, Any]]:
    """Returns configured Modal workspace profiles and marks active profile."""
    try:
        return get_available_profiles()
    except Exception as exc:
        logger.error("Failed to list profiles: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to list profiles: {exc}") from exc


@router.get("/api/sandboxes", response_model=list[dict[str, Any]])
def api_list_sandboxes(
    app_name: str | None = Query(None, description="Filter by app name (defaults to all apps if omitted)"),
    all_apps: bool = Query(True, description="Scan environment-wide without scoping to an App"),
    profile: str | None = Query(None, description="Profile name or 'all' for aggregated across profiles"),
) -> list[dict[str, Any]]:
    """Lists existing Modal sandboxes with status, instance names, and owning profiles."""
    try:
        effective_all_apps = all_apps if app_name is None else False
        running = get_sandboxes(app_name=app_name, all_apps=effective_all_apps, profile=profile)
        return enrich_sandbox_listing(get_default_store(), running, profile=profile)
    except Exception as exc:
        logger.error("Failed to list sandboxes: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to list sandboxes: {exc}") from exc


def _build_fresh_launch_request(payload: FreshSandboxLaunchPayload) -> LaunchRequest:
    """Builds a launch request, requiring a repository or name for the selected mode.

    Raises HTTPException with status 400 for an unknown mode or a missing or
    blank required field. Repository and name values are stripped of whitespace.
    """
    if payload.mode == "repo":
        if not payload.repo or not payload.repo.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target repository is required when launching a repository sandbox.")
    elif payload.mode == "standalone":
        if not payload.name or not payload.name.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Sandbox App Name is required when launching a standalone sandbox.")
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid launch mode '{payload.mode}'; expected 'repo' or 'standalone'.")

    resolved_memory = (
        None
        if (not payload.vm and "memory" not in payload.model_fields_set)
        else payload.memory
    )
    values = launch_values(payload)
    repository = payload.repo if payload.mode == "repo" else None
    for name, default in factory_tooling_defaults(repository).items():
        if name not in payload.model_fields_set:
            values[name] = default
    return LaunchRequest(
        **{**values, "memory": resolved_memory},
        profile_preview=payload.profile_preview,
        repo=payload.repo.strip() if payload.repo else None,
        testing=payload.testing,
        github_branch=payload.github_branch or "main",
        name=payload.name.strip() if payload.name else None,
    )


@router.post("/api/sandboxes", response_model=LaunchResponse)
def api_launch_fresh_sandbox(payload: FreshSandboxLaunchPayload) -> LaunchResponse:
    """Launches a fresh Modal sandbox (repository-backed or standalone).

    Failures are translated by `sandbox._outcomes.launch`: HTTPException with
    status 400 for invalid launch options, mode, required fields, or profile;
    404 for a missing file; 409 for an existing sandbox; or 500 for missing
    control plane credentials or other launch failures.
    """
    req = _build_fresh_launch_request(payload)
    response = _outcomes.launch(req, profile=payload.profile, origin="sandboxes")
    return auto_link_launch(response, enabled=payload.t3_connect,
                            profile=payload.profile)


@router.post("/api/sandboxes/stream")
def api_launch_fresh_sandbox_stream(payload: FreshSandboxLaunchPayload) -> StreamingResponse:
    """Launches a fresh sandbox and streams provisioning progress via SSE.

    JSON data events contain a `log` message, a `done` response, or an `error`
    detail. Launch request validation and launch failures are sent as error
    events after the stream starts.
    """
    def event_stream():
        q: queue.Queue[dict[str, Any] | None] = queue.Queue()

        def log_cb(msg: str) -> None:
            q.put({"type": "log", "message": msg})

        def run_launch():
            try:
                req = _build_fresh_launch_request(payload)
                response = _outcomes.launch(req, profile=payload.profile, log_cb=log_cb, origin="sandboxes")
                response = auto_link_launch(response, enabled=payload.t3_connect,
                                            profile=payload.profile, log_cb=log_cb)
                q.put({"type": "done", "response": response.model_dump()})
            except HTTPException as exc:
                q.put({"type": "error", "detail": exc.detail})
            except Exception as exc:
                logger.error("Streaming sandbox launch failed outside the launcher: %s", exc)
                q.put({"type": "error", "detail": f"Failed to launch sandbox: {exc}"})
            finally:
                q.put(None)

        start_background(run_launch, "Streaming sandbox launch")

        while True:
            try:
                item = q.get(timeout=15)
            except queue.Empty:
                # Dependency installation can be quiet for minutes. Keep the
                # stream alive while readiness is still pending.
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/api/sandboxes/{sandbox_id}/terminate")
def api_terminate_sandbox(sandbox_id: str, profile: str | None = Query(None, description="Owning profile name")) -> dict[str, Any]:
    """Terminates an active Modal sandbox by ID under its owning profile."""
    result = terminate_sandbox(sandbox_id, profile=profile)
    if result.get("status") == "error":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=result.get("error", "Termination failed"),
        )
    try:
        get_default_store().delete_apps_for_sandbox(sandbox_id)
    except Exception as exc:
        logger.debug("Skipping Factory App cleanup on terminate for %s: %s", sandbox_id, exc)
    return result


@router.post("/api/sandboxes/{sandbox_id}/snapshot", response_model=SnapshotResponse)
def api_create_snapshot(sandbox_id: str, payload: SnapshotCreatePayload) -> SnapshotResponse:
    """Captures a filesystem snapshot of a running sandbox.

    Raises HTTPException with status 500 when capture fails.
    """
    return _outcomes.capture_snapshot(
        sandbox_id,
        ttl_days=payload.ttl_days,
        terminate=payload.terminate,
        name=payload.name,
        profile=payload.profile,
        timeout=payload.timeout,
    )


@router.get("/api/snapshots", response_model=list[dict[str, Any]])
def api_list_snapshots(profile: str | None = Query(None, description="Filter snapshots by profile name")) -> list[dict[str, Any]]:
    """Lists all available snapshots in the registry."""
    try:
        return [snapshot_summary_view(item) for item in list_snapshots(profile=profile)]
    except Exception as exc:
        logger.error("Failed to list snapshots: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to list snapshots: {exc}") from exc


@router.delete("/api/snapshots/{image_id}")
def api_delete_snapshot(image_id: str) -> dict[str, Any]:
    """Removes a snapshot record from the registry.

    Raises HTTPException with status 404 if the record is not found.
    """
    if not delete_snapshot(image_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Snapshot {image_id} not found in registry")
    return {"image_id": image_id, "deleted": True}


@router.post("/api/snapshots/{image_id}/launch", response_model=LaunchResponse)
def api_launch_from_snapshot(image_id: str, payload: SnapshotLaunchPayload) -> LaunchResponse:
    """Launches a new sandbox instantiated directly from a snapshot image.

    Failures are translated by `sandbox._outcomes.launch`: HTTPException with
    status 400 for invalid launch options or profile, 404 for a missing file,
    409 for an existing sandbox, or 500 for missing control plane credentials
    or other launch failures.
    """
    try:
        req = build_snapshot_launch_request(image_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _outcomes.launch(req, profile=payload.profile, origin="snapshot")


@router.get("/", response_class=HTMLResponse)
def index_page() -> HTMLResponse:
    """Serves a minimal authenticated status page for the Control Plane API."""
    return HTMLResponse(
        "<!doctype html><html><head><title>Factory Backend</title></head>"
        "<body><h2>Factory Backend API</h2>"
        "<p>The web dashboard is served by the Next.js frontend. "
        "API health: <a href=\"/health\">/health</a>.</p></body></html>"
    )


from sandbox.model_fallback._routes import router as fallback_router
from sandbox.agent_config import router as agent_config_router

router.include_router(fallback_router)
router.include_router(agent_config_router)
router.include_router(apps_router)
router.include_router(costs_router)
router.include_router(billing_router)
router.include_router(quota_router)
router.include_router(providers_router)
router.include_router(launch_options_router)
router.include_router(decisions_router)
router.include_router(projects_router)
router.include_router(settings_router)
router.include_router(login_router)
router.include_router(claude_login_router)
router.include_router(antigravity_router)
router.include_router(opencode_router)
router.include_router(modal_profiles_router)
router.include_router(host_config_router)
router.include_router(settings_transfer_router)
router.include_router(credentials_transfer_router)
router.include_router(scratchpad_router)
router.include_router(issue_router)
router.include_router(t3_pairing_router)
router.include_router(host_t3_router)
router.include_router(create_t3_connect_router())
router.include_router(create_device_signins_router())
router.include_router(dashboard_deploy_router)
router.include_router(docs_deploy_router)


def _automation_service():
    return make_service(get_default_store())


def _issue_workspace_store():
    return IssueWorkspaceStore(get_default_store().db_path)


def _issue_workspace_service():
    automation = _automation_service()
    return IssueWorkspaceService(
        automation.repo_catalog,
        automation.allowed_org,
        automation.github,
        store=_issue_workspace_store(),
        model_catalog=automation.model_catalog,
        sign_in_ready=automation.sign_in_ready,
    )


router.include_router(create_host_signins_router(lambda: host_signin_store(get_default_store())))


def create_app(*, lifespan: Any | None = None) -> FastAPI:
    """Constructs the Factory Backend FastAPI application with maintenance middleware and host routes."""
    app_instance = FastAPI(
        title="Factory Backend",
        description="Web UI and REST API for managing Modal sandboxes, snapshots, and Factory Apps.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app_instance.include_router(host_router)
    app_instance.include_router(router)
    # Automation registration owns request-aware dashboard/scoped auth and must
    # not inherit the global dashboard Basic-auth dependency.
    app_instance.include_router(create_automations_router(_automation_service, management_permission=check_authentication))
    app_instance.include_router(create_issue_workspace_router(_issue_workspace_service, management_permission=check_authentication))
    # T3 usage sync routes accept only writer-scoped Bearer tokens; management endpoints use Basic Auth.
    from sandbox.t3_usage import create_router as create_t3_usage_router

    app_instance.include_router(create_t3_usage_router(management_permission=check_authentication))
    # Drive backup and restore: management routes use Basic Auth; Google's callback uses its one-time OAuth state.
    app_instance.include_router(create_drive_backup_router(management_permission=check_authentication))
    app_instance.include_router(codex_router)
    app_instance.include_router(claude_router)
    app_instance.add_middleware(MaintenanceMiddleware)
    return app_instance


app = create_app()
