"""Authenticated routes that forward deployment requests to the Factory Host."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from sandbox.dashboard_self_deploy import DashboardDeployRecord, DashboardDeployPayload
from sandbox._deployment_forwarding import forward_deployment

router = APIRouter(tags=["dashboard-deploy"])


class DashboardRefreshRequest(BaseModel):
    action: Literal["build", "deployment"]


@router.post("/api/dashboard/deploy", response_model=DashboardDeployRecord, status_code=202)
def trigger(payload: DashboardDeployPayload | None = None):
    return forward_deployment("/api/dashboard/deploy", method="POST", payload=payload.model_dump() if payload else {})


@router.get("/api/dashboard/deploy")
def latest():
    return forward_deployment("/api/dashboard/deploy")


@router.get("/api/dashboard/deploy/{deploy_id}", response_model=DashboardDeployRecord)
def get(deploy_id: str):
    return forward_deployment(f"/api/dashboard/deploy/{deploy_id}")


@router.post("/api/dashboard/deploy/{deploy_id}/retry", response_model=DashboardDeployRecord, status_code=202)
def retry(deploy_id: str):
    return forward_deployment(f"/api/dashboard/deploy/{deploy_id}/retry", method="POST")


@router.post("/api/dashboard/deploy/{deploy_id}/refresh", response_model=DashboardDeployRecord, status_code=202)
def refresh(deploy_id: str, payload: DashboardRefreshRequest):
    return forward_deployment(
        f"/api/dashboard/deploy/{deploy_id}/refresh", method="POST", payload=payload.model_dump(),
    )
