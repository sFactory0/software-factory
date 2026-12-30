"""Eligibility, reasons and the aggregate reason of an automatic lease.

Pure functions over rows: no transaction, no clock other than the ``now`` passed in.
"""

from __future__ import annotations

from typing import Iterable, Sequence

ELIGIBLE = "eligible"
NONE_CONFIGURED = "none_configured"
NOT_FOUND = "not_found"
NOT_SELECTED = "not_selected"
# The reasons a Provider can report when every Sign-in is blocked, most useful to an operator first.
_AGGREGATE_ORDER = ("all_in_use", "login_in_progress", "unknown_held", "not_ready", "removal_pending")


def login_active(row, now: float) -> bool:
    """True while a login attempt holds the Sign-in (expired holds are cleared before this runs)."""
    until = row["login_until"]
    return until is not None and until > now


def reason(row, leases: Sequence, now: float) -> str:
    """Why this Sign-in cannot be leased now, or ``ELIGIBLE``. ``leases`` are the Sign-in's lease rows."""
    if row["removal_pending"]:
        return "removal_pending"
    if login_active(row, now):
        return "login_in_progress"
    held = any(lease["state"] == "held" for lease in leases)
    # A held exclusive lease makes its Sign-in unknown; a shared hold never blocks other consumers.
    if row["state"] == "unknown" or (held and row["sharing"] == "exclusive"):
        return "unknown_held"
    if row["state"] != "ready":
        return "not_ready"
    if row["sharing"] == "exclusive" and leases:
        return "all_in_use"
    return ELIGIBLE


def aggregate(reasons: Iterable[str]) -> str:
    """The one reason an automatic lease reports when no Sign-in of the Provider is eligible."""
    present = set(reasons)
    if not present:
        return NONE_CONFIGURED
    return next((candidate for candidate in _AGGREGATE_ORDER if candidate in present), "not_ready")
