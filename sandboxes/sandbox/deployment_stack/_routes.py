"""Factory Backend routes for the Core Deployment Stack settings section."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ._models import (
    DeploymentStackConflict,
    DeploymentStackRun,
    DeploymentStackStatus,
    DeploymentStackUnavailable,
)
from ._service import DeploymentStackService, default_service


class DeployBody(BaseModel):
    commit: str | None = None
    supersede: bool = False


class RefreshBody(BaseModel):
    action: Literal["build", "deployment"]


def create_router(service_factory=None, *, vercel_dashboards_getter=None) -> APIRouter:
    get_service = service_factory or (lambda: default_service(vercel_dashboards_getter))
    router = APIRouter(tags=["Core Deployment Stack"])

    def action(fn):
        try:
            return fn()
        except DeploymentStackUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        except DeploymentStackConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @router.get("/api/deployment-stack", response_model=DeploymentStackStatus)
    def deployment_stack_status():
        return get_service().status()

    @router.post("/api/deployment-stack/deploy", status_code=202, response_model=DeploymentStackRun)
    def deploy_deployment_stack(payload: DeployBody | None = None):
        return action(lambda: get_service().start(
            payload.commit if payload else None, supersede=bool(payload.supersede) if payload else False,
        ))

    @router.post("/api/deployment-stack/{run_id}/retry", status_code=202, response_model=DeploymentStackRun)
    def retry_deployment_stack(run_id: str):
        return action(lambda: get_service().retry(run_id))

    @router.post("/api/deployment-stack/{run_id}/refresh", status_code=202, response_model=DeploymentStackRun)
    def refresh_deployment_stack(run_id: str, payload: RefreshBody):
        return action(lambda: get_service().refresh(run_id, payload.action))

    return router
