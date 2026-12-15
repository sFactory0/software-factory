"""Frozen copy of the pre-unification OpenCode models, used only to write legacy rows for migration tests."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

REJECTED = "OpenCode rejected the API key."
NO_SUBSCRIPTION = "No active OpenCode Go subscription."


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class SignIn(BaseModel):
    # repr=False keeps the key out of tracebacks and accidental log lines.
    key: str = Field(repr=False)
    imported: bool = False
    status: Literal["unchecked", "signed_in", "sign_in_required"] = "unchecked"
    checked_at: str | None = None
    detail: str | None = None
    updated_at: str = Field(default_factory=now_iso)


class State(BaseModel):
    initialized: bool = False
    sign_in: SignIn | None = None


def key_hint(key: str) -> str:
    # Never reveal the whole of a short value.
    return "…" + key[-4:] if len(key) >= 12 else "…"


def public_sign_in(row: SignIn | None) -> dict:
    if row is None:
        return {"sign_in": None}
    return {"sign_in": {
        "status": row.status, "key_hint": key_hint(row.key), "imported": row.imported,
        "checked_at": row.checked_at, "detail": row.detail, "updated_at": row.updated_at,
    }}
