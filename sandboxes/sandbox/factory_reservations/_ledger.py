"""SQLite ledger of Factory Reservations on the Factory Host (ADR 0188).

Each reservation is one row. Acquisition, renewal, release and takeover run inside `BEGIN IMMEDIATE`, so two agents
racing for the same scope are serialized by SQLite. Tokens are shown once and stored only as SHA-256 digests.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
import time
from typing import Callable, Iterator
import uuid

from ._scopes import SCOPES, checked_scope, covers

LEDGER_FILE = "factory-reservations.sqlite3"
DEFAULT_TTL_SECONDS = 30 * 60
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 24 * 60 * 60
MAX_TEXT = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS reservations (
  id TEXT PRIMARY KEY,
  scope TEXT NOT NULL CHECK(scope IN ('live','staging','host')),
  owner TEXT NOT NULL,
  purpose TEXT NOT NULL,
  token_hash TEXT NOT NULL,
  created_at REAL NOT NULL,
  heartbeat_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  released_at REAL,
  release_reason TEXT,
  taken_over_by TEXT
);
CREATE INDEX IF NOT EXISTS reservations_open ON reservations(released_at, scope);
"""


class ReservationError(Exception):
    code = "error"

    def __init__(self, message: str, holders: list[dict] | None = None):
        super().__init__(message)
        self.holders = list(holders or [])


class ReservationConflict(ReservationError):
    """Another reservation (active or stale) blocks the requested scope."""

    code = "conflict"


class ReservationRefused(ReservationError):
    """The caller may not use this reservation: wrong token, released, stale, or wrong scope."""

    code = "refused"


class ReservationUnavailable(ReservationError):
    """The Factory Host ledger could not be reached, so the caller cannot prove the scope is free."""

    code = "unavailable"


DEFAULT_HOST_STATE_DIR = "/opt/factory-reservations"


def default_ledger_path() -> Path:
    """The standalone Factory Host reservation ledger path."""
    return Path(os.environ.get("FACTORY_RESERVATIONS_DIR", DEFAULT_HOST_STATE_DIR)) / LEDGER_FILE


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def _public(row: sqlite3.Row, now: float) -> dict:
    if row["released_at"] is not None:
        state = "released"
    elif row["expires_at"] <= now:
        state = "stale"
    else:
        state = "active"
    released = row["released_at"]
    return {
        "id": row["id"],
        "scope": row["scope"],
        "owner": row["owner"],
        "purpose": row["purpose"],
        "state": state,
        "created_at": _iso(row["created_at"]),
        "heartbeat_at": _iso(row["heartbeat_at"]),
        "heartbeat_age_seconds": max(0, int(now - row["heartbeat_at"])),
        "expires_at": _iso(row["expires_at"]),
        "released_at": _iso(released) if released is not None else None,
        "release_reason": row["release_reason"],
        "taken_over_by": row["taken_over_by"],
    }


def _checked_text(value: str, field: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(f"A reservation needs a {field}.")
    if len(text) > MAX_TEXT:
        raise ValueError(f"The reservation {field} is longer than {MAX_TEXT} characters.")
    return text


def _checked_ttl(seconds: int) -> int:
    if not isinstance(seconds, int) or not MIN_TTL_SECONDS <= seconds <= MAX_TTL_SECONDS:
        raise ValueError(
            f"A reservation lasts between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS} seconds; got {seconds}."
        )
    return seconds


def _open_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute("SELECT * FROM reservations WHERE released_at IS NULL ORDER BY created_at, id").fetchall()


def _blockers(db: sqlite3.Connection, scope: str, *, exclude: str | None = None) -> list[sqlite3.Row]:
    conflicting = SCOPES[scope].conflicts
    return [row for row in _open_rows(db) if row["scope"] in conflicting and row["id"] != exclude]


def _conflict(scope: str, blockers: list[sqlite3.Row], now: float) -> ReservationConflict:
    lines = []
    for row in blockers:
        view = _public(row, now)
        lines.append(
            f"{view['id']} ({SCOPES[view['scope']].label}, {view['state']}) held by {view['owner']} "
            f"for '{view['purpose']}', last heartbeat {view['heartbeat_age_seconds']}s ago"
        )
    if any(row["expires_at"] <= now for row in blockers):
        advice = (
            "A stale reservation has missed its heartbeat. Confirm its work has stopped, then run "
            "`modal-sandbox reservation takeover <id> --purpose ... --confirm-previous-work-stopped`."
        )
    else:
        advice = "Wait for the holder to release it, or ask the holder to finish."
    message = f"The {SCOPES[scope].label} is reserved: " + "; ".join(lines) + f". {advice}"
    return ReservationConflict(message, [_public(row, now) for row in blockers])


class ReservationLedger:
    """Reservations for one Factory Host. Methods return public records; only `acquire` returns a token."""

    def __init__(self, path: str | Path | None = None, *, clock: Callable[[], float] = time.time):
        self.path = Path(path) if path is not None else default_ledger_path()
        self._clock = clock
        self._initialize()

    def acquire(self, *, scope: str, owner: str, purpose: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> dict:
        scope = checked_scope(scope)
        owner = _checked_text(owner, "owner")
        purpose = _checked_text(purpose, "purpose")
        ttl = _checked_ttl(ttl_seconds)
        with self._transaction() as db:
            now = self._clock()
            blockers = _blockers(db, scope)
            if blockers:
                raise _conflict(scope, blockers, now)
            return self._insert(db, scope, owner, purpose, ttl, now)

    def renew(self, *, reservation_id: str, token: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> dict:
        ttl = _checked_ttl(ttl_seconds)
        with self._transaction() as db:
            now = self._clock()
            row = _owned_row(db, reservation_id, token)
            if row["released_at"] is not None:
                raise ReservationRefused(f"Reservation {reservation_id} was released; acquire a new one.")
            db.execute(
                "UPDATE reservations SET heartbeat_at=?, expires_at=? WHERE id=?",
                (now, now + ttl, reservation_id),
            )
            return _public(_row(db, reservation_id), now)

    def release(self, *, reservation_id: str, token: str) -> dict:
        with self._transaction() as db:
            now = self._clock()
            row = _owned_row(db, reservation_id, token)
            if row["released_at"] is None:
                db.execute(
                    "UPDATE reservations SET released_at=?, release_reason='released' WHERE id=?",
                    (now, reservation_id),
                )
            return _public(_row(db, reservation_id), now)

    def takeover(
        self,
        *,
        reservation_id: str,
        owner: str,
        purpose: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        confirmed: bool = False,
    ) -> dict:
        """Replaces a stale reservation after its previous work has been confirmed stopped."""
        if confirmed is not True:
            raise ReservationRefused(
                "Taking over a reservation needs --confirm-previous-work-stopped: confirm that the previous "
                "holder's work has stopped first."
            )
        owner = _checked_text(owner, "owner")
        purpose = _checked_text(purpose, "purpose")
        ttl = _checked_ttl(ttl_seconds)
        with self._transaction() as db:
            now = self._clock()
            row = _row(db, reservation_id)
            if row is None:
                raise ReservationRefused(f"No reservation {reservation_id} exists.")
            if row["released_at"] is not None:
                raise ReservationRefused(f"Reservation {reservation_id} was already released.")
            if row["expires_at"] > now:
                raise ReservationRefused(
                    f"Reservation {reservation_id} is still active; only a stale reservation can be taken over."
                )
            blockers = _blockers(db, row["scope"], exclude=reservation_id)
            if blockers:
                raise _conflict(row["scope"], blockers, now)
            successor = self._insert(db, row["scope"], owner, purpose, ttl, now)
            db.execute(
                "UPDATE reservations SET released_at=?, release_reason='taken_over', taken_over_by=? WHERE id=?",
                (now, successor["id"], reservation_id),
            )
            successor["taken_over"] = reservation_id
            return successor

    def verify(self, *, reservation_id: str, token: str, scope: str) -> dict:
        """Confirms a caller's reservation is active and covers `scope`. Stale reservations are refused."""
        scope = checked_scope(scope)
        with self._transaction() as db:
            now = self._clock()
            row = _owned_row(db, reservation_id, token)
            if row["released_at"] is not None:
                raise ReservationRefused(f"Reservation {reservation_id} was released.")
            if row["expires_at"] <= now:
                raise ReservationRefused(
                    f"Reservation {reservation_id} is stale (no heartbeat for "
                    f"{int(now - row['heartbeat_at'])}s). Stop new operations; renew it only if its work is still "
                    "running, or have it taken over after confirming that work has stopped."
                )
            if not covers(row["scope"], scope):
                raise ReservationRefused(
                    f"Reservation {reservation_id} covers the {SCOPES[row['scope']].label}, not the {SCOPES[scope].label}."
                )
            return _public(row, now)

    def status(self, *, scope: str | None = None) -> list[dict]:
        if scope is not None:
            checked_scope(scope)
        with self._transaction() as db:
            now = self._clock()
            rows = [row for row in _open_rows(db) if scope is None or row["scope"] == scope]
            return [_public(row, now) for row in rows]

    def check(self, *, scope: str) -> None:
        """Raises ReservationConflict if acquiring `scope` would currently fail. Used to refuse work early."""
        scope = checked_scope(scope)
        with self._transaction() as db:
            now = self._clock()
            blockers = _blockers(db, scope)
            if blockers:
                raise _conflict(scope, blockers, now)

    def _insert(self, db: sqlite3.Connection, scope: str, owner: str, purpose: str, ttl: int, now: float) -> dict:
        reservation_id = uuid.uuid4().hex
        token = secrets.token_urlsafe(32)
        db.execute(
            "INSERT INTO reservations(id,scope,owner,purpose,token_hash,created_at,heartbeat_at,expires_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (reservation_id, scope, owner, purpose, _digest(token), now, now, now + ttl),
        )
        return {**_public(_row(db, reservation_id), now), "token": token}

    def _initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.path.parent.chmod(0o700)
        except OSError:
            pass
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        finally:
            db.close()
        _restrict(self.path)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=15000")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            else:
                db.execute("COMMIT")
        finally:
            db.close()
            _restrict(self.path)


def _row(db: sqlite3.Connection, reservation_id: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()


def _owned_row(db: sqlite3.Connection, reservation_id: str, token: str) -> sqlite3.Row:
    row = _row(db, reservation_id)
    # One message for unknown ids and wrong tokens, so a caller cannot probe which reservations exist.
    if row is None or not hmac.compare_digest(row["token_hash"], _digest(token or "")):
        raise ReservationRefused("Unknown reservation or wrong token.")
    return row


def _restrict(path: Path) -> None:
    for candidate in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        if candidate.exists():
            try:
                candidate.chmod(0o600)
            except OSError:
                pass
