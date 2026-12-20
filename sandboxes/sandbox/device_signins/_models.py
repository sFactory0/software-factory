"""Private device state and strict public projections."""

from typing import Any

from pydantic import BaseModel, Field

from sandbox._time import utc_now_iso as now_iso


class DeviceRecord(BaseModel):
    id: str
    environment_id: str
    name: str
    status: str = "connecting"
    error: str | None = None
    approval_code: str | None = None
    access_url: str | None = None
    instances: list[dict[str, Any]] = Field(default_factory=list)
    attempt: dict[str, Any] | None = None
    revocation_status: str | None = None
    updated_at: str = Field(default_factory=now_iso)
    identity: dict[str, Any] = Field(default_factory=dict)
    session: dict[str, Any] | None = None
    account_user_id: str = ""
    generation: int = 0


class DeviceState(BaseModel):
    devices: list[DeviceRecord] = Field(default_factory=list)
    revision: int = 0


def public_device(row: DeviceRecord) -> dict:
    attempt = row.attempt
    safe_attempt = None
    if attempt:
        safe_attempt = {key: attempt.get(key) for key in (
            "id", "instance_id", "phase", "authorization_url", "expires_at", "error"
        )}
    return {
        "id": row.id,
        "environment_id": row.environment_id,
        "name": row.name,
        "status": row.status,
        "error": row.error,
        "approval_code": row.approval_code,
        "access_url": row.access_url,
        "instances": [{key: instance.get(key) for key in (
            "instance_id", "name", "managed", "signed_in", "account"
        )} for instance in row.instances],
        "attempt": safe_attempt,
        "revocation_status": row.revocation_status,
        "updated_at": row.updated_at,
    }
