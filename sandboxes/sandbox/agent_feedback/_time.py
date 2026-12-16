"""UTC storage stamps for Agent Feedback, and the IST labels shown beside them."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sandbox.config import FACTORY_DEFAULT_TIMEZONE


def utc_now_iso() -> str:
    """Now as UTC ISO 8601. Stored strings also sort in time order as plain text: '+' sorts before '.'."""
    return datetime.now(timezone.utc).isoformat()


def ist_label(utc_iso: str) -> str:
    """A stored UTC timestamp as ``YYYY-MM-DD HH:MM:SS IST`` in the Factory's own timezone."""
    moment = datetime.fromisoformat(utc_iso).astimezone(ZoneInfo(FACTORY_DEFAULT_TIMEZONE))
    return moment.strftime("%Y-%m-%d %H:%M:%S %Z")
