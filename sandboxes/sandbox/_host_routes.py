"""Factory Host API routes (/health, /launch, /snapshot, /api/internal/maintenance/*)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from sandbox import _outcomes
from sandbox._auth import check_authentication
from sandbox.core import (
    LaunchRequest,
    LaunchResponse,
    SnapshotRequest,
    SnapshotResponse,
)
from sandbox.deployments._admission import local_tracker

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
    """Provisions a new sandbox synchronously and returns connection metadata.

    Failures are translated by `sandbox._outcomes.launch`. An explicit `req.profile`
    is resolved by the launcher itself, not eagerly here; an unnamed launch uses the
    configured active Modal Profile.
    """
    return _outcomes.launch(req, origin="cli")


@host_router.post(
    "/snapshot",
    response_model=SnapshotResponse,
    dependencies=[Depends(check_authentication)],
)
def snapshot(req: SnapshotRequest) -> SnapshotResponse:
    """Captures a filesystem snapshot of a target running sandbox.

    The request has no profile field, so capture uses the configured active Modal
    Profile and refuses termination of a sandbox owned by another profile before
    capture.
    """
    return _outcomes.capture_snapshot(
        req.sandbox_id,
        ttl_days=req.ttl_days,
        terminate=req.terminate,
        name=req.name,
        timeout=req.timeout,
    )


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
