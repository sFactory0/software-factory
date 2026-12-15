"""Login attempts: the public attempt state machine and its hold on one Sign-in.

An attempt is public JSON in ``sign_ins.login``; its secrets (PKCE verifier, device data) live in
``sign_ins.login_secret`` and never leave this module except through ``secret``. A login holds its
Sign-in from ``begin`` until it ends, so no lease can be granted meanwhile.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from typing import Any, Mapping

from . import _selection, _store

logger = logging.getLogger(__name__)

ATTEMPT_SECONDS = 900
ACTIVE = frozenset({"starting", "pending", "saving"})
TERMINAL = frozenset({"success", "failed", "cancelled", "expired"})
STATUSES = ACTIVE | TERMINAL
CHANGEABLE = frozenset({"status", "detail", "authorization_url", "verification_url", "user_code"})
_DROPPED_WHEN_ENDED = ("user_code", "verification_url")
_EXPIRED_DETAIL = "Login expired. Start a new login."


def _sign_in(conn: sqlite3.Connection, sign_in_id: str) -> sqlite3.Row:
    row = _store.sign_in(conn, sign_in_id)
    if row is None:
        raise KeyError(sign_in_id)
    return row


def _attempt(row: sqlite3.Row) -> dict[str, Any] | None:
    return json.loads(row["login"]) if row["login"] else None


def _end(conn: sqlite3.Connection, sign_in_id: str, attempt: dict[str, Any]) -> dict[str, Any]:
    """Store a terminal attempt: release the hold, drop the secrets and the pending device data."""
    for key in _DROPPED_WHEN_ENDED:
        attempt.pop(key, None)
    _store.set_sign_in(conn, sign_in_id, login=json.dumps(attempt), login_secret=None, login_until=None)
    return attempt


def settle(conn: sqlite3.Connection, now: float) -> int:
    """Expire every login hold that has passed its end. Returns how many attempts changed."""
    due = _store.login_holds_due(conn, now)
    for row in due:
        attempt = json.loads(row["login"] or "{}")
        attempt.update(status="expired", detail=_EXPIRED_DETAIL)
        _end(conn, row["id"], attempt)
        logger.info("Sign-in login attempt expired; the previous credentials are kept")
    return len(due)


def active_attempt(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str) -> tuple[sqlite3.Row, dict]:
    """The row and the attempt when ``attempt_id`` is the live attempt of this Sign-in, else a conflict."""
    row = _sign_in(conn, sign_in_id)
    attempt = _attempt(row)
    if (attempt is None or attempt.get("id") != attempt_id or attempt.get("status") not in ACTIVE
            or not _selection.login_active(row, now)):
        raise RuntimeError("Sign-in attempt is no longer active")
    return row, attempt


def begin(conn: sqlite3.Connection, now: float, sign_in_id: str) -> dict[str, Any]:
    """Start a login hold. A live attempt is returned as it is; a leased or removed Sign-in is refused."""
    row = _sign_in(conn, sign_in_id)
    if row["removal_pending"]:
        raise RuntimeError("Sign-in is being removed")
    if _store.lease_count(conn, sign_in_id):
        raise RuntimeError("Sign-in is currently in use")
    current = _attempt(row)
    if current and current.get("status") in ACTIVE and _selection.login_active(row, now):
        return current
    attempt = {"id": uuid.uuid4().hex, "status": "starting", "detail": "Starting sign-in",
               "expires_at": now + ATTEMPT_SECONDS}
    _store.set_sign_in(conn, sign_in_id, login=json.dumps(attempt), login_secret=None,
                       login_until=now + ATTEMPT_SECONDS)
    return attempt


def poll(conn: sqlite3.Connection, sign_in_id: str) -> dict[str, Any] | None:
    return _attempt(_sign_in(conn, sign_in_id))


def cancel(conn: sqlite3.Connection, now: float, sign_in_id: str) -> dict[str, Any] | None:
    """Cancel the live attempt, if any. The stored credentials are untouched."""
    attempt = _attempt(_sign_in(conn, sign_in_id))
    if attempt is None:
        return None
    if attempt.get("status") in ACTIVE:
        attempt.update(status="cancelled", detail="Sign-in cancelled")
        _end(conn, sign_in_id, attempt)
    return attempt


def update(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str,
           changes: Mapping[str, Any]) -> dict[str, Any]:
    """Advance the live attempt with public fields only: status, detail, URLs and the user code."""
    _, attempt = active_attempt(conn, now, sign_in_id, attempt_id)
    if set(changes) - CHANGEABLE:
        raise ValueError("Unsupported login attempt field")
    if changes.get("status", "starting") not in STATUSES:
        raise ValueError("Unknown login status")
    if changes.get("status") == "success":
        raise ValueError("A login succeeds only through publish_login")
    attempt.update(changes)
    if attempt["status"] in TERMINAL:
        return _end(conn, sign_in_id, attempt)
    _store.set_sign_in(conn, sign_in_id, login=json.dumps(attempt))
    return attempt


def claim_exchange(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str) -> dict[str, Any]:
    """Move a pending attempt to verification, so one code is exchanged at most once."""
    _, attempt = active_attempt(conn, now, sign_in_id, attempt_id)
    if attempt.get("status") != "pending":
        raise RuntimeError("Sign-in code exchange is no longer available")
    attempt.update(status="saving", detail="Verifying sign-in")
    _store.set_sign_in(conn, sign_in_id, login=json.dumps(attempt))
    return attempt


def fail(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str, detail: str) -> dict | None:
    """Fail the live attempt. A superseded or expired attempt is left as it is; credentials are kept."""
    try:
        _, attempt = active_attempt(conn, now, sign_in_id, attempt_id)
    except RuntimeError:
        return _attempt(_sign_in(conn, sign_in_id))
    attempt.update(status="failed", detail=detail)
    return _end(conn, sign_in_id, attempt)


def set_secret(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str,
               secret: Mapping[str, Any]) -> None:
    active_attempt(conn, now, sign_in_id, attempt_id)
    _store.set_sign_in(conn, sign_in_id, login_secret=json.dumps(dict(secret)))


def secret(conn: sqlite3.Connection, now: float, sign_in_id: str, attempt_id: str) -> dict[str, Any]:
    row, _ = active_attempt(conn, now, sign_in_id, attempt_id)
    if not row["login_secret"]:
        raise RuntimeError("Sign-in attempt is no longer active")
    return json.loads(row["login_secret"])


def succeed(attempt: dict[str, Any]) -> dict[str, Any]:
    """The public view of an attempt whose credentials were published."""
    attempt.update(status="success", detail="Ready")
    for key in _DROPPED_WHEN_ENDED:
        attempt.pop(key, None)
    return attempt
