"""Durable private records and redacted public views for T3 Connect."""

from typing import Literal

from pydantic import BaseModel, Field

from sandbox._time import utc_now_iso as now_iso


class DeviceAttempt(BaseModel):
    id: str
    status: Literal["pending", "success", "cancelled", "expired", "error"] = "pending"
    verification_url: str | None = None
    user_code: str | None = None
    expires_at: str | None = None
    error: str | None = None
    device_code: str | None = None
    poll_interval: int = 5
    next_poll_at: float = 0
    generation: int = 0


class LinkRecord(BaseModel):
    sandbox_id: str
    profile: str | None = None
    name: str | None = None
    status: Literal["linked", "linking", "unlinking", "unlinked", "capacity", "error"] = "unlinked"
    desired: bool = False
    error_code: str | None = None
    error: str | None = None
    updated_at: str = Field(default_factory=now_iso)
    retries: int = 0
    next_retry_at: float = 0
    cleanup_attempts: int = 0
    generation: int = 0
    environment_id: str | None = None
    proof: str | None = None
    remote_id: str | None = None
    cleanup_before_retry: bool = False
    creation_started: bool = False
    remote_revoked: bool = False


class ConnectState(BaseModel):
    account_user_id: str | None = None
    account_email: str | None = None
    access_token: str | None = None
    refresh_token: str | None = None
    token_expires_at: float = 0
    token_retry_at: float = 0
    refresh_failures: int = 0
    disconnect_pending: bool = False
    reauth_required: bool = False
    attempt: DeviceAttempt | None = None
    links: list[LinkRecord] = Field(default_factory=list)
    revision: int = 0


def public_attempt(attempt: DeviceAttempt | None) -> dict | None:
    if not attempt:
        return None
    return {k: getattr(attempt, k) for k in ("id", "status", "verification_url", "user_code", "expires_at", "error")}


def public_link(link: LinkRecord) -> dict:
    return {k: getattr(link, k) for k in ("sandbox_id", "profile", "name", "status", "desired", "error_code", "error", "updated_at")}

