"""HTTP adapter. Parent mounts dashboard routes behind its Basic-auth dependency."""

from __future__ import annotations

from typing import Any, Callable
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ._models import TaskCreate, TaskUpdate
from ._service import AutomationService
from ._store import AutomationConflict


class EnableBody(BaseModel):
    enabled: bool


class CredentialBody(BaseModel):
    repositories: list[str]


class AnswerBody(BaseModel):
    request_id: str
    answers: dict[str, Any] | str


class IssueRunBody(BaseModel):
    repo: str
    number: int = Field(ge=1)
    fingerprint: str


class IssueGraphBody(BaseModel):
    repo: str


def create_router(
    service_getter: Callable[[], AutomationService],
    *,
    management_permission: Callable[[Request], object] | None = None,
) -> APIRouter:
    router = APIRouter()

    def service():
        return service_getter()

    def dashboard(request: Request):
        if management_permission is None:
            raise HTTPException(403, "Dashboard authentication required")
        # Existing auth dependencies raise HTTPException on failure.
        if management_permission(request) is False:
            raise HTTPException(403, "Dashboard authentication required")

    def registration_scope(
        request: Request, credential_id: str | None, credential: str | None
    ) -> set[str] | None:
        # Presence of either scoped header commits the request to scoped auth before any
        # repository catalog or task lookup. A bad credential must never inherit Basic auth.
        if credential_id is not None or credential is not None:
            if not credential_id or not credential:
                raise HTTPException(403, "Repository-scoped task credential is invalid")
            repos = service().verify_credential(credential_id, credential)
            if repos is None:
                raise HTTPException(403, "Repository-scoped task credential is invalid")
            return repos
        dashboard(request)
        return None

    def invoke(fn):
        try:
            return fn()
        except KeyError:
            raise HTTPException(404, "Automation record not found") from None
        except AutomationConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post("/api/automations")
    def create_task(
        request: Request,
        payload: TaskCreate,
        x_automation_credential_id: str | None = Header(default=None),
        x_automation_credential: str | None = Header(default=None),
    ):
        scope = registration_scope(
            request, x_automation_credential_id, x_automation_credential
        )
        s = service()
        try:
            repo, _ = s.catalog_repository(payload.repo)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if scope is not None and repo.casefold() not in scope:
            raise HTTPException(403, "Repository-scoped task credential is invalid")
        return invoke(lambda: s.create(payload))

    @router.get("/api/automation-issues")
    def list_automation_issues(request: Request, repo: str, cursor: str | None = None):
        dashboard(request)
        return invoke(lambda: service().list_automation_issues(repo, cursor))

    @router.get("/api/automation-issue-graph")
    def get_issue_graph(request: Request, repo: str):
        dashboard(request)
        return invoke(lambda: service().issue_dependency_graph(repo))

    @router.post("/api/automation-issue-graph/refresh")
    def refresh_issue_graph(request: Request, payload: IssueGraphBody):
        dashboard(request)
        return invoke(lambda: service().refresh_issue_dependency_graph(payload.repo))

    @router.get("/api/automation-repository-settings")
    def get_repository_settings(request: Request, repo: str):
        dashboard(request)
        return invoke(lambda: service().repository_settings(repo))

    @router.put("/api/automation-repository-settings")
    def put_repository_settings(request: Request, payload: TaskCreate):
        dashboard(request)
        return invoke(lambda: service().save_repository_settings(payload))

    @router.post("/api/automation-issues/run")
    def run_automation_issue(request: Request, payload: IssueRunBody):
        dashboard(request)
        return invoke(lambda: service().run_automation_issue(payload.repo, payload.number, payload.fingerprint))

    @router.get("/api/automations")
    def list_tasks(request: Request):
        dashboard(request)
        return service().list()

    @router.get("/api/automations/credentials")
    def list_credentials(request: Request):
        dashboard(request)
        return {"credentials": service().list_credentials()}

    @router.get("/api/automations/{task_id}")
    def get_task(request: Request, task_id: str):
        dashboard(request)
        return invoke(lambda: service().get(task_id))

    @router.put("/api/automations/{task_id}")
    def update_task(request: Request, task_id: str, payload: TaskUpdate):
        dashboard(request)
        return invoke(lambda: service().update(task_id, payload))

    @router.post("/api/automations/{task_id}/check")
    def check_task(
        request: Request,
        task_id: str,
        x_automation_credential_id: str | None = Header(default=None),
        x_automation_credential: str | None = Header(default=None),
    ):
        scope = registration_scope(
            request, x_automation_credential_id, x_automation_credential
        )
        s = service()
        try:
            repo = s.get(task_id).repo
        except KeyError:
            raise HTTPException(404, "Automation task not found") from None
        if scope is not None and repo.casefold() not in scope:
            raise HTTPException(403, "Repository-scoped task credential is invalid")
        return invoke(lambda: s.check(task_id))

    @router.post("/api/automations/{task_id}/enable")
    def enable_task(request: Request, task_id: str, body: EnableBody):
        dashboard(request)
        return invoke(lambda: service().enable(task_id, body.enabled))

    @router.post("/api/automations/{task_id}/run")
    def run_task(request: Request, task_id: str):
        dashboard(request)
        return invoke(lambda: service().run_now(task_id))

    @router.get("/api/automation-runs/{run_id}")
    def get_run(request: Request, run_id: str):
        dashboard(request)
        return invoke(lambda: service().get_run(run_id))

    @router.get("/api/automation-runs/{run_id}/canvas")
    def get_run_canvas(request: Request, run_id: str):
        dashboard(request)
        return invoke(lambda: service().canvas(run_id))

    @router.post("/api/automation-runs/{run_id}/cancel")
    def cancel_run(request: Request, run_id: str):
        dashboard(request)
        return invoke(lambda: service().cancel(run_id))

    @router.post("/api/automation-runs/{run_id}/answer")
    def answer_run(request: Request, run_id: str, payload: AnswerBody):
        dashboard(request)
        return invoke(lambda: service().answer_run(run_id, payload.request_id, payload.answers))

    @router.post("/api/automation-runs/{run_id}/resume")
    def resume_run(request: Request, run_id: str):
        dashboard(request)
        return invoke(lambda: service().resume(run_id))

    @router.post("/api/automations/credentials")
    def issue_credential(request: Request, body: CredentialBody):
        dashboard(request)
        return invoke(lambda: service().issue_credential(body.repositories))

    @router.delete("/api/automations/credentials/{credential_id}")
    def revoke_credential(request: Request, credential_id: str):
        dashboard(request)
        service().revoke_credential(credential_id)
        return {"revoked": True}

    return router
