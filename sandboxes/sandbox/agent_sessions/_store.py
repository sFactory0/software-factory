"""Durable Agent Workflow and Agent Session records in factory.db (ADR 0232)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
import secrets
import time
from pathlib import Path

from sandbox.factory_db import FactoryDatabase

DEFAULT_SESSION_SECONDS = 30 * 60
MAX_SESSION_SECONDS = DEFAULT_SESSION_SECONDS
DEFAULT_WORKFLOW_SECONDS = 8 * 60 * 60
MAX_WORKFLOW_SECONDS = DEFAULT_WORKFLOW_SECONDS
BOOTSTRAP_SECONDS = 2 * 60

_INVALID_BOOTSTRAP = "The Agent Session login link is invalid or expired."
_INVALID_SESSION = "The Agent Session is invalid or expired."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_workflows (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    deadline_at REAL NOT NULL,
    session_ttl_seconds INTEGER NOT NULL,
    revoked_at REAL
);

CREATE TABLE IF NOT EXISTS agent_session_bootstraps (
    digest TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES agent_workflows(id),
    expires_at REAL NOT NULL,
    used_at REAL
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES agent_workflows(id),
    digest TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked_at REAL
);

CREATE INDEX IF NOT EXISTS agent_session_bootstraps_workflow
    ON agent_session_bootstraps(workflow_id);
CREATE INDEX IF NOT EXISTS agent_sessions_workflow
    ON agent_sessions(workflow_id);
"""


class AgentSessionError(ValueError):
    """An Agent Session login code or session token is invalid, expired, or revoked."""


@dataclass(frozen=True)
class StartedWorkflow:
    """A new workflow and its single-use browser login code."""

    workflow_id: str
    code: str = field(repr=False)
    bootstrap_expires_at: float
    workflow_deadline: float
    session_ttl_seconds: int


@dataclass(frozen=True)
class ExchangedSession:
    """A browser session token returned once when its login code is exchanged."""

    token: str = field(repr=False)
    workflow_id: str
    expires_at: float
    workflow_deadline: float


@dataclass(frozen=True)
class AgentSession:
    """An active session verified by the Factory Backend."""

    session_id: str
    workflow_id: str
    expires_at: float
    workflow_deadline: float


@dataclass(frozen=True)
class EndedWorkflow:
    """The outcome of ending a workflow; repeated calls are idempotent."""

    workflow_id: str
    found: bool
    revoked_sessions: int


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _bounded(value: int | None, default: int, maximum: int) -> int:
    if value is None:
        return default
    return max(1, min(int(value), maximum))


class AgentSessionStore:
    """Start, exchange, verify, refresh, and end Agent Sessions."""

    def __init__(self, database: FactoryDatabase | str | Path, *, clock: Callable[[], float] = time.time):
        self.database = FactoryDatabase.coerce(database)
        self.clock = clock
        self.database.register_schema("agent_sessions", _SCHEMA)

    def _now(self, now: float | None) -> float:
        return float(self.clock() if now is None else now)

    def start(
        self,
        *,
        label: str = "",
        ttl_seconds: int | None = None,
        session_ttl_seconds: int | None = None,
        now: float | None = None,
    ) -> StartedWorkflow:
        """Create a workflow bounded to eight hours and one short-lived login code."""
        current = self._now(now)
        ttl = _bounded(ttl_seconds, DEFAULT_WORKFLOW_SECONDS, MAX_WORKFLOW_SECONDS)
        session_ttl = _bounded(session_ttl_seconds, DEFAULT_SESSION_SECONDS, MAX_SESSION_SECONDS)
        deadline = current + ttl
        bootstrap_expires = min(current + BOOTSTRAP_SECONDS, deadline)
        workflow_id = secrets.token_hex(16)
        code = secrets.token_urlsafe(32)
        clean_label = str(label or "").strip()[:200]
        with self.database.transaction() as connection:
            connection.execute(
                "DELETE FROM agent_session_bootstraps WHERE expires_at <= ?",
                (current,),
            )
            connection.execute(
                "INSERT INTO agent_workflows "
                "(id, label, created_at, deadline_at, session_ttl_seconds) VALUES (?, ?, ?, ?, ?)",
                (workflow_id, clean_label, current, deadline, session_ttl),
            )
            connection.execute(
                "INSERT INTO agent_session_bootstraps (digest, workflow_id, expires_at) VALUES (?, ?, ?)",
                (_digest(code), workflow_id, bootstrap_expires),
            )
        return StartedWorkflow(
            workflow_id=workflow_id,
            code=code,
            bootstrap_expires_at=bootstrap_expires,
            workflow_deadline=deadline,
            session_ttl_seconds=session_ttl,
        )

    def _active_row(self, connection, token: str, current: float):
        if not isinstance(token, str) or not token.strip():
            return None
        return connection.execute(
            """
            SELECT s.id AS session_id, s.workflow_id, s.expires_at,
                   w.deadline_at, w.session_ttl_seconds
            FROM agent_sessions AS s
            JOIN agent_workflows AS w ON w.id = s.workflow_id
            WHERE s.digest = ?
              AND s.revoked_at IS NULL
              AND s.expires_at > ?
              AND w.revoked_at IS NULL
              AND w.deadline_at > ?
            """,
            (_digest(token.strip()), current, current),
        ).fetchone()

    def exchange(self, code: str, *, now: float | None = None) -> ExchangedSession:
        """Consume a login code once and create one 30-minute session."""
        current = self._now(now)
        if not isinstance(code, str) or not code.strip():
            raise AgentSessionError(_INVALID_BOOTSTRAP)
        digest = _digest(code.strip())
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT workflow_id, expires_at, used_at "
                "FROM agent_session_bootstraps WHERE digest = ?",
                (digest,),
            ).fetchone()
            if row is None or row["used_at"] is not None or float(row["expires_at"]) <= current:
                raise AgentSessionError(_INVALID_BOOTSTRAP)
            workflow = connection.execute(
                "SELECT deadline_at, session_ttl_seconds, revoked_at "
                "FROM agent_workflows WHERE id = ?",
                (row["workflow_id"],),
            ).fetchone()
            if (
                workflow is None
                or workflow["revoked_at"] is not None
                or float(workflow["deadline_at"]) <= current
            ):
                raise AgentSessionError(_INVALID_BOOTSTRAP)
            deadline = float(workflow["deadline_at"])
            expires_at = min(current + int(workflow["session_ttl_seconds"]), deadline)
            token = secrets.token_urlsafe(32)
            session_id = secrets.token_hex(16)
            connection.execute(
                "UPDATE agent_session_bootstraps SET used_at = ? WHERE digest = ?",
                (current, digest),
            )
            connection.execute(
                "INSERT INTO agent_sessions "
                "(id, workflow_id, digest, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, str(row["workflow_id"]), _digest(token), current, expires_at),
            )
        return ExchangedSession(
            token=token,
            workflow_id=str(row["workflow_id"]),
            expires_at=expires_at,
            workflow_deadline=deadline,
        )

    def verify(self, token: str, *, now: float | None = None) -> AgentSession | None:
        """Resolve an active session token, or return ``None`` when unknown, expired, or revoked."""
        current = self._now(now)
        with self.database.read() as connection:
            row = self._active_row(connection, token, current)
        if row is None:
            return None
        return AgentSession(
            session_id=str(row["session_id"]),
            workflow_id=str(row["workflow_id"]),
            expires_at=float(row["expires_at"]),
            workflow_deadline=float(row["deadline_at"]),
        )

    def refresh(self, token: str, *, now: float | None = None) -> AgentSession:
        """Extend an active session by 30 minutes, never beyond its workflow deadline."""
        current = self._now(now)
        with self.database.transaction() as connection:
            row = self._active_row(connection, token, current)
            if row is None:
                raise AgentSessionError(_INVALID_SESSION)
            deadline = float(row["deadline_at"])
            expires_at = max(
                float(row["expires_at"]),
                min(current + int(row["session_ttl_seconds"]), deadline),
            )
            connection.execute(
                "UPDATE agent_sessions SET expires_at = ? WHERE id = ?",
                (expires_at, row["session_id"]),
            )
        return AgentSession(
            session_id=str(row["session_id"]),
            workflow_id=str(row["workflow_id"]),
            expires_at=expires_at,
            workflow_deadline=deadline,
        )

    def end(self, workflow_id: str, *, now: float | None = None) -> EndedWorkflow:
        """Revoke a workflow and every session it created; repeated calls are idempotent."""
        current = self._now(now)
        clean = str(workflow_id or "").strip()
        if not clean:
            return EndedWorkflow(workflow_id="", found=False, revoked_sessions=0)
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT revoked_at FROM agent_workflows WHERE id = ?",
                (clean,),
            ).fetchone()
            if row is None:
                return EndedWorkflow(workflow_id=clean, found=False, revoked_sessions=0)
            if row["revoked_at"] is None:
                connection.execute(
                    "UPDATE agent_workflows SET revoked_at = ? WHERE id = ?",
                    (current, clean),
                )
            cursor = connection.execute(
                "UPDATE agent_sessions SET revoked_at = ? "
                "WHERE workflow_id = ? AND revoked_at IS NULL",
                (current, clean),
            )
            revoked = int(cursor.rowcount or 0)
        return EndedWorkflow(workflow_id=clean, found=True, revoked_sessions=revoked)


def default_agent_session_store() -> AgentSessionStore:
    from sandbox.apps._store import get_default_store

    return AgentSessionStore(get_default_store().database)
