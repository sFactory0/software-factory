"""Factory Backend routes for Vercel sign-in, project linking, and on-request deployments."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from sandbox.projects._manifest import ProjectManifestError, validate_repo_name
from sandbox.vercel._models import VercelRecordError
from sandbox.vercel._service import VercelError, VercelService


class TeamBody(BaseModel):
    team_id: str | None = None


class LinkBody(BaseModel):
    project_id: str


class DeployBody(BaseModel):
    commit: str | None = None


def _error(exc: VercelError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _repo(repo: str) -> str:
    try:
        return validate_repo_name(repo)
    except ProjectManifestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _read(fn):
    try:
        return fn()
    except VercelError as exc:
        raise _error(exc) from None
    except VercelRecordError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


def create_router(store_or_getter, hosting, *, owner_token=None, transport=None, github=None, clock=None):
    get_store = store_or_getter if callable(store_or_getter) else (lambda: store_or_getter)
    get_hosting = hosting if callable(hosting) else (lambda: hosting)

    def service() -> VercelService:
        options = {} if clock is None else {"clock": clock}
        return VercelService(
            get_store(), get_hosting(), owner_token=owner_token, transport=transport, github=github, **options,
        )

    router = APIRouter(tags=["Vercel Hosting"])

    @router.get("/api/vercel/connection")
    def connection():
        return service().connection_view()

    @router.post("/api/vercel/refresh")
    def refresh_connection():
        try:
            return service().refresh_account()
        except VercelError as exc:
            raise _error(exc) from None

    @router.post("/api/vercel/sign-in")
    def sign_in():
        try:
            return service().sign_in_start()
        except VercelError as exc:
            raise _error(exc) from None

    @router.get("/api/vercel/sign-in")
    def poll_sign_in():
        try:
            return service().sign_in_poll()
        except VercelError as exc:
            raise _error(exc) from None

    @router.delete("/api/vercel/sign-in")
    def cancel_sign_in():
        return service().sign_in_cancel()

    @router.post("/api/vercel/disconnect")
    def disconnect():
        return service().disconnect()

    @router.post("/api/vercel/team")
    def select_team(body: TeamBody):
        try:
            return service().select_team(body.team_id)
        except VercelError as exc:
            raise _error(exc) from None

    @router.get("/api/vercel/projects")
    def list_projects():
        try:
            return service().list_projects()
        except VercelError as exc:
            raise _error(exc) from None

    @router.get("/api/projects/{repo}/vercel")
    def hosting(repo: str):
        return _read(lambda: service().hosting_view(_repo(repo)))

    @router.put("/api/projects/{repo}/vercel")
    def link(repo: str, body: LinkBody):
        return _read(lambda: service().link(_repo(repo), body.project_id))

    @router.delete("/api/projects/{repo}/vercel")
    def unlink(repo: str):
        return _read(lambda: service().unlink(_repo(repo)))

    @router.post("/api/projects/{repo}/vercel/prepare")
    def prepare(repo: str):
        return _read(lambda: service().prepare(_repo(repo)))

    @router.get("/api/projects/{repo}/vercel/commits")
    def commits(repo: str):
        return _read(lambda: service().recent_commits(_repo(repo)))

    @router.post("/api/projects/{repo}/vercel/deploy")
    def deploy(repo: str, body: DeployBody):
        return _read(lambda: service().deploy(_repo(repo), body.commit))

    @router.post("/api/projects/{repo}/vercel/refresh")
    def refresh_deployment(repo: str):
        return _read(lambda: service().refresh_deployment(_repo(repo)))

    @router.post("/api/projects/{repo}/vercel/cancel")
    def cancel_deployment(repo: str):
        return _read(lambda: service().cancel_deployment(_repo(repo)))

    return router
