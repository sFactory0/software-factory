"""HTTP routes that issue and revoke repository-scoped Development Sandbox credentials."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator

from ._store import SandboxCredentialStore, default_sandbox_credential_store

router = APIRouter(prefix="/api/sandbox-credentials", tags=["sandbox-credentials"])


class IssueBody(BaseModel):
    repository: str | None = None
    actions: list[str] = Field(default_factory=lambda: ["project-records"])

    @model_validator(mode="after")
    def _project_records_need_a_repository(self) -> "IssueBody":
        if "project-records" in self.actions and not (self.repository or "").strip():
            raise ValueError("project-records needs a repository (owner/name)")
        return self


def _operator_only(request: Request) -> None:
    if getattr(request.state, "sandbox_scope", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Dashboard authentication required",
        )


def _store() -> SandboxCredentialStore:
    return default_sandbox_credential_store()


@router.post("", status_code=status.HTTP_201_CREATED)
def issue_credential(request: Request, payload: IssueBody) -> dict:
    """Issue one credential; the operator never reuses the Dashboard password."""
    _operator_only(request)
    try:
        credential_id, secret = _store().issue(payload.repository, tuple(payload.actions))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    return {
        "id": credential_id,
        "credential": f"{credential_id}.{secret}",
        "repository": payload.repository,
        "actions": payload.actions,
    }


@router.get("")
def list_credentials(request: Request) -> dict:
    _operator_only(request)
    return {"credentials": _store().list()}


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_credential(request: Request, credential_id: str) -> None:
    _operator_only(request)
    if not _store().revoke(credential_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sandbox credential was not found.",
        )
