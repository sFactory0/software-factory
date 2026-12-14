"""Operator-only Factory Config Record API: the pinned Factory Host key for CLI commands (ADR 0211).

Sandbox credentials never reach these routes. A factory-repository sandbox receives the pin at launch, and a
project sandbox has no access to the Factory Config Store.
"""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel

from sandbox._auth import sandbox_scope
from sandbox.config_store import ConfigStoreError, ConfigStoreHTTPError

from ._config import default_config_record_store

router = APIRouter(prefix="/api/config-records", tags=["config-records"])


class ConfigRecordWritePayload(BaseModel):
    content: str
    expected_sha: str | None = None


class ConfigRecordDeletePayload(BaseModel):
    expected_sha: str


def _operator_only(request: Request) -> None:
    if sandbox_scope(request) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Dashboard authentication required",
        )


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, ConfigStoreHTTPError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Factory config record changed.")
    if isinstance(exc, ConfigStoreError):
        return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Factory config record store failed.")
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("")
def list_config_records(request: Request, directory: str = Query(...)) -> dict:
    _operator_only(request)
    try:
        entries = default_config_record_store().list_directory(directory)
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    return {"entries": entries}


@router.get("/{path:path}")
def read_config_record(request: Request, path: str) -> dict:
    _operator_only(request)
    try:
        stored = default_config_record_store().read(path)
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    if stored is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Factory config record was not found.")
    return {
        "path": stored.path,
        "sha": stored.sha,
        "content": base64.b64encode(stored.content).decode("ascii"),
    }


@router.put("/{path:path}", status_code=status.HTTP_200_OK)
def write_config_record(request: Request, path: str, payload: ConfigRecordWritePayload) -> dict:
    _operator_only(request)
    try:
        content = base64.b64decode(payload.content.encode("ascii"), validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Factory config record content is not valid base64.",
        ) from None
    try:
        stored = default_config_record_store().write(
            path, content, "Write Factory config record", expected_sha=payload.expected_sha
        )
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    return {"path": stored.path, "sha": stored.sha, "size": stored.size}


@router.delete("/{path:path}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config_record(request: Request, path: str, payload: ConfigRecordDeletePayload) -> None:
    _operator_only(request)
    try:
        default_config_record_store().delete(path, payload.expected_sha, "Delete Factory config record")
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
