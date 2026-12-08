"""Factory Backend routes for the Google Drive usage backup and restore controls."""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from sandbox.age_passphrase import InvalidPassphrase, NotDecryptable
from sandbox.config import resolve_factory_endpoint
from sandbox.t3_usage import UsageStoreBusy

from ._crypto import BackupCryptoError
from ._google import DriveAuthError, DriveRejected, DriveUnavailable
from ._service import DASHBOARD_RETURN, MAX_ARCHIVE_BYTES, DriveBackupService

logger = logging.getLogger(__name__)


class ClientSettings(BaseModel):
    client_id: str
    client_secret: str | None = None


class DriveRestoreRequest(BaseModel):
    file_id: str
    passphrase: str = ""


class RestoreTokenRequest(BaseModel):
    token: str


def create_router(
    service_getter: Callable[[], DriveBackupService] | None = None,
    *,
    management_permission: Callable[[Request], object] | None = None,
) -> APIRouter:
    router = APIRouter()
    cached: DriveBackupService | None = None

    def service() -> DriveBackupService:
        nonlocal cached
        if service_getter is not None:
            return service_getter()
        if cached is None:
            from sandbox.apps._store import get_default_store

            cached = DriveBackupService(get_default_store())
        return cached

    def require_management(request: Request) -> None:
        if management_permission is None or management_permission(request) is False:
            raise HTTPException(403, "Dashboard authentication required")

    def fail(exc: Exception) -> HTTPException:
        if isinstance(exc, DriveAuthError):
            return HTTPException(409, str(exc))
        if isinstance(exc, DriveRejected):
            return HTTPException(400, str(exc))
        if isinstance(exc, DriveUnavailable):
            return HTTPException(503, str(exc), headers={"Retry-After": "60"})
        if isinstance(exc, UsageStoreBusy):
            return HTTPException(503, str(exc), headers={"Retry-After": "30"})
        if isinstance(exc, (InvalidPassphrase, NotDecryptable, ValueError)):
            return HTTPException(400, str(exc))
        if isinstance(exc, BackupCryptoError):
            return HTTPException(503, str(exc))
        if isinstance(exc, FileNotFoundError):
            return HTTPException(404, "The backup archive was not found.")
        return HTTPException(500, "The Google Drive backup operation failed.")

    def handled(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - the route maps a known, fixed message
            raise fail(exc) from None

    @router.get("/api/drive-backup/status")
    def get_status(_: None = Depends(require_management)):
        return handled(service().status)

    @router.put("/api/drive-backup/client")
    def put_client(payload: ClientSettings, _: None = Depends(require_management)):
        return handled(
            lambda: service().save_client(payload.client_id, payload.client_secret)
        )

    @router.post("/api/drive-backup/connect")
    def post_connect(_: None = Depends(require_management)):
        return handled(service().begin_connect)

    @router.get("/api/drive-backup/callback")
    def get_callback(
        code: str | None = None, state: str | None = None, error: str | None = None
    ):
        """Google's browser redirect; the one-time OAuth state is the credential, not Basic Auth."""
        if error or not code or not state:
            return RedirectResponse(_return_url("error"), status_code=303)
        try:
            service().complete_connect(code, state)
        except Exception as exc:  # noqa: BLE001 - the browser gets a fixed result, not an internal message
            logger.warning("Google Drive connection failed (%s).", type(exc).__name__)
            return RedirectResponse(_return_url("error"), status_code=303)
        return RedirectResponse(_return_url("connected"), status_code=303)

    @router.post("/api/drive-backup/disconnect")
    def post_disconnect(_: None = Depends(require_management)):
        return handled(service().disconnect)

    @router.post("/api/drive-backup/backup")
    def post_backup(_: None = Depends(require_management)):
        return handled(lambda: service().start_backup("manual"))

    @router.get("/api/drive-backup/archives")
    def get_archives(_: None = Depends(require_management)):
        return handled(lambda: {"archives": service().list_archives()})

    @router.get("/api/drive-backup/archives/{file_id}/download")
    def get_download(file_id: str, _: None = Depends(require_management)):
        name, data = handled(lambda: service().download_archive(file_id))
        safe = "".join(ch for ch in name if ch.isalnum() or ch in "._-") or "usage-backup.tar.gz.age"
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{safe}"'},
        )

    @router.post("/api/drive-backup/recovery-passphrase")
    def post_recovery_passphrase(_: None = Depends(require_management)):
        return handled(lambda: {"passphrase": service().recovery_passphrase()})

    @router.post("/api/drive-backup/restore/preview")
    def post_preview(
        payload: DriveRestoreRequest,
        _: None = Depends(require_management),
    ):
        return handled(
            lambda: service().preview_from_drive(payload.file_id, payload.passphrase)
        )

    @router.post("/api/drive-backup/restore/upload")
    async def post_upload(
        request: Request,
        x_backup_passphrase: str = Header(default=""),
        x_backup_filename: str = Header(default="uploaded-backup.tar.gz.age"),
        _: None = Depends(require_management),
    ):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_ARCHIVE_BYTES:
            raise HTTPException(413, "That backup archive is too large to restore.")
        service_instance = service()
        service_instance.state_root.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(
            prefix=".drive-restore-upload-", dir=str(service_instance.state_root)
        )
        path = Path(name)
        received = 0
        try:
            with open(fd, "wb") as handle:  # noqa: ASYNC230 - written to a local staging file
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > MAX_ARCHIVE_BYTES:
                        raise HTTPException(
                            413, "That backup archive is too large to restore."
                        )
                    handle.write(chunk)
            return handled(
                lambda: service().preview_upload(
                    path, x_backup_filename, x_backup_passphrase
                )
            )
        except Exception:
            path.unlink(missing_ok=True)
            raise

    @router.post("/api/drive-backup/restore/confirm")
    def post_confirm(
        payload: RestoreTokenRequest, _: None = Depends(require_management)
    ):
        return handled(lambda: service().confirm_restore(payload.token))

    @router.post("/api/drive-backup/restore/cancel")
    def post_cancel(
        payload: RestoreTokenRequest, _: None = Depends(require_management)
    ):
        handled(lambda: service().cancel_restore(payload.token))
        return {"ok": True}

    return router


def _return_url(result: str) -> str:
    endpoint = resolve_factory_endpoint().rstrip("/")
    return (
        f"{endpoint}{DASHBOARD_RETURN}&drive={result}"
        if endpoint
        else f"{DASHBOARD_RETURN}&drive={result}"
    )
