"""Operator-only Shared Agent Skills API backed by the Central Config Store GitHub `config` repository."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict

from sandbox._auth import sandbox_scope
from sandbox.skills._bundle import snapshot_view
from sandbox.skills._errors import (
    SkillsError,
    SkillsStaleError,
    SkillsUnavailableError,
    SkillsUnconfiguredError,
    SkillsValidationError,
)
from sandbox.skills._store import SkillsService, default_service


class SkillFileChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    content: str | None = None
    deleted: bool = False


class SkillsCommitPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: str
    message: str
    expected_head_sha: str
    changes: list[SkillFileChange]


def _operator_only(request: Request) -> None:
    if sandbox_scope(request) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Dashboard authentication required",
        )


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, SkillsValidationError):
        detail = {
            "code": "skills_validation_failed",
            "message": str(exc),
            "errors": list(exc.errors),
        }
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    if isinstance(exc, SkillsStaleError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "skills_stale_conflict", "message": str(exc)},
        )
    if isinstance(exc, SkillsUnconfiguredError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "github_connection_unavailable", "message": str(exc)},
        )
    if isinstance(exc, SkillsUnavailableError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "skills_store_unavailable", "message": str(exc)},
        )
    if isinstance(exc, SkillsError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "skills_error", "message": str(exc)},
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail={"code": "skills_store_unavailable", "message": "The Shared Agent Skills store failed."},
    )


def create_router(get_service: Callable[[], SkillsService] | None = None) -> APIRouter:
    def service() -> SkillsService:
        return get_service() if get_service is not None else default_service()

    router = APIRouter(prefix="/api/skills", tags=["skills"])

    @router.get("")
    def list_skills(request: Request) -> dict:
        _operator_only(request)
        try:
            return snapshot_view(service().read())
        except Exception as exc:  # noqa: BLE001 - every store failure maps to one API error
            raise _error(exc) from None

    @router.post("/commit", status_code=status.HTTP_200_OK)
    def commit_skill(request: Request, payload: SkillsCommitPayload) -> dict:
        _operator_only(request)
        changes: list[tuple[str, str | None]] = []
        for change in payload.changes:
            if change.deleted and change.content is not None:
                raise _error(
                    SkillsValidationError([f"'{change.path}': send either content or deleted, not both."])
                )
            if not change.deleted and change.content is None:
                raise _error(
                    SkillsValidationError([f"'{change.path}': send file content or mark it deleted."])
                )
            changes.append((change.path, None if change.deleted else change.content))
        try:
            result = service().commit(
                skill=payload.skill,
                message=payload.message,
                expected_head_sha=payload.expected_head_sha,
                changes=changes,
            )
            return snapshot_view(result.snapshot)
        except Exception as exc:  # noqa: BLE001 - every store failure maps to one API error
            raise _error(exc) from None

    return router


router = create_router()
