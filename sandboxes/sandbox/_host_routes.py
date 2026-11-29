"""Factory Host API routes (/health, /launch, /snapshot, /api/internal/maintenance/*)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
import modal
from pydantic import BaseModel

from sandbox._auth import check_authentication
from sandbox.core import (
    LaunchRequest,
    LaunchResponse,
    SnapshotRequest,
    SnapshotResponse,
    capture_snapshot_core,
)
from sandbox.deployments._admission import local_tracker
from sandbox.launcher import launch_sandbox

logger = logging.getLogger(__name__)

FACTORY_BACKEND_APP_NAME = "factory-backend"

host_router = APIRouter()


class MaintenanceOwnerPayload(BaseModel):
    owner: str


@host_router.get("/health")
def health() -> dict[str, str]:
    """Endpoint liveness and readiness probe."""
    return {"status": "ok", "app": FACTORY_BACKEND_APP_NAME}


@host_router.post(
    "/launch",
    response_model=LaunchResponse,
    dependencies=[Depends(check_authentication)],
)
def launch(req: LaunchRequest) -> LaunchResponse:
    """Provisions a new sandbox synchronously and returns connection metadata."""
    try:
        _, response = launch_sandbox(req)
        return response
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except FileNotFoundError as exc:
        err_msg = str(exc)
        if "credentials" in err_msg.lower() or "github-orgs" in err_msg.lower() or "gh_token" in err_msg.lower():
            logger.error("Factory Backend missing credentials: %s", err_msg)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Factory Backend missing credentials: {err_msg}. Ensure GH_TOKEN is present in .env and redeploy.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=err_msg,
        ) from exc
    except modal.exception.AlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Sandbox already exists: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Sandbox launch failed: {exc}",
        ) from exc


@host_router.post(
    "/snapshot",
    response_model=SnapshotResponse,
    dependencies=[Depends(check_authentication)],
)
def snapshot(req: SnapshotRequest) -> SnapshotResponse:
    """Captures a filesystem snapshot of a target running sandbox."""
    try:
        return capture_snapshot_core(
            sandbox_id=req.sandbox_id,
            ttl_days=req.ttl_days,
            terminate=req.terminate,
            name=req.name,
            timeout=req.timeout,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Snapshot capture failed: {exc}",
        ) from exc


@host_router.post(
    "/api/internal/maintenance/close",
    dependencies=[Depends(check_authentication)],
)
def maintenance_close(payload: MaintenanceOwnerPayload) -> dict[str, Any]:
    """Closes the Factory Backend write gate for owner and returns active tickets."""
    try:
        active = local_tracker.close_admission(payload.owner)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"owner": payload.owner, "active": active}


@host_router.get(
    "/api/internal/maintenance/status",
    dependencies=[Depends(check_authentication)],
)
def maintenance_status() -> dict[str, Any]:
    """Returns current durable maintenance gate owner and in-memory active tickets."""
    return local_tracker.admission_status()


@host_router.post(
    "/api/internal/maintenance/open",
    dependencies=[Depends(check_authentication)],
)
def maintenance_open(payload: MaintenanceOwnerPayload) -> dict[str, Any]:
    """Releases the Factory Backend maintenance gate held by owner."""
    try:
        local_tracker.open_admission(payload.owner)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return local_tracker.admission_status()
