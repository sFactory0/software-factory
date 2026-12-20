"""Shared UTC timestamp helpers for persisted records and API payloads."""

from __future__ import annotations

from datetime import UTC, datetime


def now_iso() -> str:
    """Return the current UTC time as a whole-second ISO 8601 timestamp ending in Z."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def utc_now_iso() -> str:
    """Return the current UTC time as a full-precision ISO 8601 timestamp with offset."""
    return datetime.now(UTC).isoformat()
