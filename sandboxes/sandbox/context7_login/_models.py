"""The pending Context7 device flow and its explicitly redacted view."""

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from sandbox._time import now_iso


def expires_at_iso(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_expired(value: str) -> bool:
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return True
    return moment <= datetime.now(timezone.utc)


class Pending(BaseModel):
    device_code: str = Field(repr=False)
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None = None
    expires_at: str
    interval: int = 5
    # The API-key label Context7 shows; random per flow, never a credential.
    name: str


class State(BaseModel):
    client_id: str | None = None
    pending: Pending | None = None


def public_view(state: State) -> dict:
    row = state.pending
    if row is None:
        return {"pending": None}
    return {"pending": {
        "user_code": row.user_code,
        "verification_uri": row.verification_uri,
        "verification_uri_complete": row.verification_uri_complete,
        "expires_at": row.expires_at,
        "interval": row.interval,
    }}
