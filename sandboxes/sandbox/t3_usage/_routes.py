"""FastAPI router for Factory Host T3 Code usage storage (Bearer-scoped sandbox routes, host-grant bundle download, and Basic-auth admin routes)."""

from __future__ import annotations

import logging
import mimetypes
from typing import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from sandbox._auth import verify_host_grant
from sandbox.config import resolve_factory_endpoint

from ._report import T3UsageReportService, T3UsageTimeZoneError, normalize_time_zone
from ._store import PayloadTooLargeError, T3UsageStore, UsageStoreBusy
from ._tokens import (
    DEFAULT_USAGE_TTL_SECS,
    decode_usage_token,
    make_writer_id,
    t3_usage_secret,
    usage_token,
    validate_writer_id,
)


class TokenRequest(BaseModel):
    writer_id: str | None = None
    sandbox_name: str | None = None
    endpoint: str | None = None
    ttl: int = Field(default=DEFAULT_USAGE_TTL_SECS, ge=60, le=7 * 86400)


class PruneRequest(BaseModel):
    days: int = Field(default=92, ge=1, le=3650)


class ReportRefreshRequest(BaseModel):
    time_zone: str = "UTC"


logger = logging.getLogger(__name__)


def _request_endpoint(request: Request, explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    host = (
        (request.headers.get("x-forwarded-host") or request.headers.get("host") or "")
        .split(",")[0]
        .strip()
    )
    if proto and host:
        return f"{proto}://{host}".rstrip("/")
    resolved = resolve_factory_endpoint()
    if resolved:
        return resolved.rstrip("/")
    parsed = urlsplit(str(request.base_url))
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(401, "T3 usage bearer token required")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(401, "T3 usage bearer token required")
    return parts[1].strip()


def create_router(
    store_getter: Callable[[], T3UsageStore] | None = None,
    *,
    management_permission: Callable[[Request], object] | None = None,
    secret_getter: Callable[[], str] | None = None,
    report_getter: Callable[[], T3UsageReportService] | None = None,
) -> APIRouter:
    router = APIRouter()

    def store() -> T3UsageStore:
        if store_getter is not None:
            return store_getter()
        from sandbox.apps._store import get_default_store

        return T3UsageStore(get_default_store().root_dir)

    def resolve_secret() -> str:
        if secret_getter is not None:
            return secret_getter()
        return t3_usage_secret()

    def report() -> T3UsageReportService:
        if report_getter is not None:
            return report_getter()
        return T3UsageReportService(store())

    def require_management(request: Request) -> None:
        if management_permission is None or management_permission(request) is False:
            raise HTTPException(403, "Dashboard authentication required")

    def require_writer(authorization: str | None = Header(default=None)) -> str:
        token = _extract_bearer(authorization)
        try:
            return decode_usage_token(token, resolve_secret())
        except ValueError as exc:
            raise HTTPException(401, str(exc)) from None

    def require_bundle_reader(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> str:
        if verify_host_grant(request):
            return "host-grant"
        return require_writer(authorization)

    @router.get("/api/t3-usage/manifest")
    def get_manifest(_writer_id: str = Depends(require_writer)):
        return store().manifest()

    @router.get("/api/t3-usage/bundle")
    def get_bundle(
        paths: list[str] | None = Query(default=None),
        _writer_id: str = Depends(require_bundle_reader),
    ):
        try:
            tar_bytes = store().build_bundle_tar_gz(paths or None)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return Response(
            content=tar_bytes,
            media_type="application/gzip",
            headers={"Content-Disposition": 'attachment; filename="t3-usage.tar.gz"'},
        )

    @router.get("/api/t3-usage/files/{rel_path:path}")
    def get_file(rel_path: str, _writer_id: str = Depends(require_writer)):
        try:
            data, sha256, mtime_ns = store().read_rel_path(rel_path)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except FileNotFoundError:
            raise HTTPException(404, "Usage file not found") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        media_type = mimetypes.guess_type(rel_path)[0] or "application/octet-stream"
        return Response(
            content=data,
            media_type=media_type,
            headers={"X-Sha256": sha256, "X-Mtime-Ns": str(mtime_ns)},
        )

    @router.put("/api/t3-usage/files/{rel_path:path}")
    async def put_file(
        rel_path: str,
        request: Request,
        x_sha256: str | None = Header(default=None),
        x_mtime_ns: str | None = Header(default=None),
        writer_id: str = Depends(require_writer),
    ):
        mtime_ns: int | None = None
        if x_mtime_ns is not None and x_mtime_ns.strip():
            try:
                mtime_ns = int(x_mtime_ns.strip())
            except ValueError:
                raise HTTPException(400, "X-Mtime-Ns must be an integer") from None
            if mtime_ns < 0:
                raise HTTPException(400, "X-Mtime-Ns must be non-negative")
        body = await request.body()
        try:
            result = store().put_writer_file(
                writer_id,
                rel_path,
                body,
                mtime_ns=mtime_ns,
                sha256=x_sha256,
            )
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except UsageStoreBusy as exc:
            raise HTTPException(503, str(exc), headers={"Retry-After": "30"}) from None
        except PayloadTooLargeError as exc:
            raise HTTPException(413, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"ok": True, **result}

    @router.post("/api/t3-usage/tokens")
    def mint_token(
        payload: TokenRequest,
        request: Request,
        _: None = Depends(require_management),
    ):
        try:
            writer_id = (
                validate_writer_id(payload.writer_id)
                if payload.writer_id
                else make_writer_id(payload.sandbox_name)
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        secret = resolve_secret()
        endpoint = _request_endpoint(request, payload.endpoint)
        creds = usage_token(endpoint, secret, writer_id, ttl=payload.ttl)
        if not creds:
            raise HTTPException(
                400, f"Cannot issue T3 usage token for endpoint {endpoint!r}"
            )
        return creds

    @router.get("/api/t3-usage/status")
    def get_status(_: None = Depends(require_management)):
        return store().status()

    @router.post("/api/t3-usage/compact")
    def post_compact(_: None = Depends(require_management)):
        return {"ok": True, **store().compact()}

    @router.post("/api/t3-usage/prune")
    def post_prune(
        payload: PruneRequest | None = None,
        _: None = Depends(require_management),
    ):
        days = payload.days if payload is not None else 92
        return {"ok": True, **store().prune(days=days)}

    @router.get("/api/usage/report")
    def get_report(_: None = Depends(require_management)):
        """Return the last successfully calculated dashboard report, if any."""
        return {"report": report().load()}

    @router.post("/api/usage/report/refresh")
    def refresh_report(
        payload: ReportRefreshRequest | None = None,
        _: None = Depends(require_management),
    ):
        """Recalculate the dashboard report using T3 Code's own usage reader."""
        time_zone = payload.time_zone if payload is not None else "UTC"
        try:
            time_zone = normalize_time_zone(time_zone)
        except T3UsageTimeZoneError as exc:
            raise HTTPException(400, str(exc)) from None
        try:
            return {"report": report().refresh(time_zone=time_zone)}
        except Exception as exc:
            logger.exception("T3 usage report refresh failed")
            raise HTTPException(502, f"Usage report refresh failed: {exc}") from None

    return router
