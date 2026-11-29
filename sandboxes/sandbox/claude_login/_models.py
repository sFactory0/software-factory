"""Durable Claude login state; PKCE secrets remain only in Record."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, StrictBool


def now() -> datetime:
    return datetime.now(timezone.utc)


class Scope(BaseModel):
    profile: str | None = None
    testing: StrictBool = False


class Attempt(BaseModel):
    id: str
    status: Literal[
        "starting",
        "pending",
        "saving",
        "succeeded",
        "cancelled",
        "expired",
        "failed",
        "unknown",
    ] = "starting"
    started_at: datetime
    expires_at: datetime
    finished_at: datetime | None = None
    authorization_url: str | None = None
    error: str | None = None
    worker_started: bool = False


class Record(BaseModel):
    attempt: Attempt | None = None
    pkce_verifier: str | None = None
    pkce_state: str | None = None
    lease: str | None = None
    lease_until: datetime | None = None
    account: str | None = None
    last_login_at: datetime | None = None
    publication_kind: Literal["login", "quota"] | None = None
    publication_digest: str | None = None
    publication_account: str | None = None


class ProfileView(BaseModel):
    profile: str
    role: str
    saved_login: bool
    state: str
    owner: str | None
    account: str | None
    last_login_at: datetime | None
    attempt: Attempt | None
    clearable_at: datetime | None = None


class PoolView(BaseModel):
    modal_profile: str | None
    environment: str
    testing: bool
    volume_prefix: str
    profiles: list[ProfileView] = Field(default_factory=list)


class AttemptIndex(BaseModel):
    record_key: str
    scope: dict
    label: str
