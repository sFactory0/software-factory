"""Frozen copy of the pre-unification Antigravity models, used only to write legacy rows for migration tests."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


def now() -> float:
    return datetime.now(timezone.utc).timestamp()


class Credentials(BaseModel):
    access_token: str = ""
    refresh_token: str
    expires_at: float = 0
    client_id: str
    client_secret: str


class Attempt(BaseModel):
    id: str
    status: Literal["starting", "waiting", "completing", "success", "error", "cancelled", "expired"] = "starting"
    authorization_url: str | None = None
    expires_at: float
    error: str | None = None

    @property
    def active(self) -> bool:
        return self.status in {"starting", "waiting", "completing"}


class Account(BaseModel):
    id: str
    name: str
    instance_id: str
    quota_key: str
    subject: str | None = None
    email: str | None = None
    credentials: Credentials | None = None
    sign_in_required: bool = False
    version: int = 0
    attempt: Attempt | None = None
    imported: bool = False


class State(BaseModel):
    initialized: bool = False
    accounts: list[Account] = Field(default_factory=list)
    used_instances: list[str] = Field(default_factory=list)


def public_account(row: Account) -> dict:
    attempt = row.attempt.model_dump() if row.attempt else None
    return {
        "id": row.id, "name": row.name, "instance_id": row.instance_id,
        "email": row.email, "signed_in": bool(row.credentials) and not row.sign_in_required,
        "sign_in_required": row.sign_in_required, "attempt": attempt,
    }
