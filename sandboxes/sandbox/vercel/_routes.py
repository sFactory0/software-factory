"""Factory Backend routes for Vercel sign-in, project linking, and on-request deployments."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from sandbox.projects._manifest import ProjectManifestError, validate_repo_name
from sandbox.vercel._models import VercelRecordError
from sandbox.vercel._client import VercelApiError
from sandbox.vercel._service import VercelError, VercelService
from sandbox.vercel._source_store import SourceArchiveStore, read_upload


class TeamBody(BaseModel):
    team_id: str | None = None


class LinkBody(BaseModel):
    project_id: str


class DeployBody(BaseModel):
    commit: str | None = None
    kinds: list[str] | None = None
    recover: bool = False


class RefreshBody(BaseModel):
    kinds: list[str] | None = None


class PreviewReleaseBody(BaseModel):
    commit: str | None = None


class PreviewAliasBody(BaseModel):
    url: str


def _error(exc: VercelError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _preview_error(exc: VercelError | VercelApiError) -> HTTPException:
    return HTTPException(status_code=getattr(exc, "status", None) or 502, detail=str(exc))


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


def create_router(store_or_getter, hosting, *, owner_token=None, transport=None, github=None, clock=None,
                  usage=None, dashboards=None, previews=None, sources: SourceArchiveStore | None = None):
    get_store = store_or_getter if callable(store_or_getter) else (lambda: store_or_getter)
    get_hosting = hosting if callable(hosting) else (lambda: hosting)
    get_usage = None if usage is None else (usage if callable(usage) else (lambda: usage))
    get_dashboards = None if dashboards is None else (dashboards if callable(dashboards) else (lambda: dashboards))
    get_previews = None if previews is None else (previews if callable(previews) else (lambda: previews))
    get_sources = None if sources is None else (lambda: sources)

    def service() -> VercelService:
        options = {} if clock is None else {"clock": clock}
        return VercelService(
            get_store(), get_hosting(), owner_token=owner_token, transport=transport, github=github, **options,
        )

    router = APIRouter(tags=["Vercel Hosting"])

    @router.get("/api/vercel/connection")
    def connection():
        return service().connection_view()

    @router.get("/api/vercel/usage")
    def usage_snapshot():
        if get_usage is None:
            return {"available": False, "connected": False, "error": "Vercel usage is not configured."}
        return get_usage().snapshot()

    @router.post("/api/vercel/usage/refresh")
    def refresh_usage():
        if get_usage is None:
            raise HTTPException(status_code=503, detail="Vercel usage is not configured.")
        try:
            return get_usage().refresh()
        except VercelError as exc:
            raise _error(exc) from None

    @router.get("/api/vercel/dashboards")
    def dashboards_status():
        if get_dashboards is None:
            return {"available": False, "configured": False, "data": None}
        return get_dashboards().status()

    @router.put("/api/vercel/source/{commit}")
    async def upload_source(commit: str, request: Request):
        # The caller uploads one pinned commit's archive before a dashboard or Preview release exports it (ADR 0203; #782).
        if get_sources is None:
            raise HTTPException(status_code=503, detail="Vercel source archive upload is not configured.")
        try:
            data = await read_upload(request.stream())
            return await run_in_threadpool(get_sources().stage, commit, data)
        except VercelError as exc:
            raise _error(exc) from None

    @router.post("/api/vercel/dashboards/deploy")
    def dashboards_deploy(body: DeployBody):
        if get_dashboards is None:
            raise HTTPException(status_code=503, detail="Vercel dashboard hosting is not configured.")
        if not body.commit:
            raise HTTPException(status_code=422, detail="A full commit is required.")
        try:
            return get_dashboards().deploy(body.commit, kinds=body.kinds, recover=body.recover)
        except VercelError as exc:
            raise _error(exc) from None

    @router.post("/api/vercel/preview/release")
    def preview_release(body: PreviewReleaseBody):
        # Deploy Preview Factory's release: the Preview role and commit are written before the upload (ADR 0212).
        if get_previews is None:
            raise HTTPException(status_code=503, detail="Vercel Preview release is not configured.")
        if not body.commit:
            raise HTTPException(status_code=422, detail="A full commit is required.")
        try:
            return get_previews().release(body.commit)
        except (VercelError, VercelApiError) as exc:
            raise _preview_error(exc) from None

    @router.get("/api/vercel/preview/deployments/{deployment_id}")
    def preview_deployment(deployment_id: str):
        if get_previews is None:
            raise HTTPException(status_code=503, detail="Vercel Preview release is not configured.")
        try:
            return get_previews().deployment_state(deployment_id)
        except (VercelError, VercelApiError) as exc:
            raise _preview_error(exc) from None

    @router.post("/api/vercel/preview/alias")
    def preview_alias(body: PreviewAliasBody):
        if get_previews is None:
            raise HTTPException(status_code=503, detail="Vercel Preview release is not configured.")
        try:
            return get_previews().alias(body.url)
        except (VercelError, VercelApiError) as exc:
            raise _preview_error(exc) from None

    @router.post("/api/vercel/dashboards/refresh")
    def dashboards_refresh(body: RefreshBody | None = None):
        if get_dashboards is None:
            raise HTTPException(status_code=503, detail="Vercel dashboard hosting is not configured.")
        try:
            return get_dashboards().refresh(kinds=body.kinds if body is not None else None)
        except VercelError as exc:
            raise _error(exc) from None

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
