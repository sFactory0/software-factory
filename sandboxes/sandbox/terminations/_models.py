"""Model and classification rules for one Development Sandbox termination."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field

TerminationReason = Literal["operator_terminated", "lifetime_reached", "unknown"]
TerminationSource = Literal["factory", "observed"]

# Modal creates and polls timestamps on different hosts; a few minutes of clock
# skew must not turn a real lifetime expiry into Unknown.
LIFETIME_TOLERANCE_SECS = 300


def utc_now_iso() -> str:
    """Returns the current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def parse_iso(value: str | None) -> datetime | None:
    """Parses an ISO timestamp, returning None when it is missing or malformed."""
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def classify_observed_termination(
    *,
    created_at: str | None,
    timeout_secs: int | None,
    observed_at: str | None,
    exit_code: int | None,
) -> TerminationReason:
    """Confirms a lifetime expiry only when the exit code and observed time agree.

    Modal uses exit code 124 for a hard timeout and 0 for an idle timeout
    (ADR 0133). Because the current launch sets idle timeout equal to lifetime,
    either code at or after the recorded deadline confirms the configured
    lifetime. A kill, crash, or early stop has no confirmed cause here.
    """
    if exit_code not in (0, 124):
        return "unknown"
    created = parse_iso(created_at)
    observed = parse_iso(observed_at)
    if created is None or observed is None or not timeout_secs or timeout_secs <= 0:
        return "unknown"
    deadline = created + timedelta(seconds=int(timeout_secs))
    if observed >= deadline - timedelta(seconds=LIFETIME_TOLERANCE_SECS):
        return "lifetime_reached"
    return "unknown"


class SandboxTermination(BaseModel):
    """Why a stopped Development Sandbox stopped, and the evidence available for that judgment."""

    sandbox_id: str
    backend: Literal["modal", "openshell", "docker"] = "modal"
    sandbox_name: str | None = None
    app_name: str | None = None
    profile: str | None = None
    software_factory_commit: str | None = None
    created_at: str | None = None
    timeout_secs: int | None = None
    reason: TerminationReason = "unknown"
    source: TerminationSource = "observed"
    stopped_at: str | None = None
    observed_at: str = Field(default_factory=utc_now_iso)
    exit_code: int | None = None
    updated_at: str = Field(default_factory=utc_now_iso)
