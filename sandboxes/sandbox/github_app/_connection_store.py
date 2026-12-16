"""Durable GitHub Organization Connection flows and connection metadata.

One App installation and organization belong to a Factory Host. App credentials
remain write-only Host Configuration values; this store holds the non-secret
organization/installation state and pending App Manifest flows. Only the flow
table holds a transitional private key until installation completes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import secrets

from sandbox.factory_db import FactoryDatabase

_SCHEMA = """
CREATE TABLE IF NOT EXISTS github_app_connection (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    organization TEXT,
    app_id TEXT,
    app_slug TEXT,
    installation_id TEXT,
    repository_selection TEXT,
    permissions_json TEXT NOT NULL DEFAULT '{}',
    repositories_count INTEGER,
    status TEXT NOT NULL,
    error TEXT,
    verified_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS github_app_flows (
    state TEXT PRIMARY KEY,
    phase TEXT NOT NULL,
    account_type TEXT NOT NULL,
    organization TEXT,
    return_url TEXT,
    app_id TEXT,
    app_slug TEXT,
    app_private_key TEXT,
    installation_id TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS github_app_flows_phase ON github_app_flows (phase, created_at);
"""

FLOW_TTL = timedelta(minutes=15)
FLOW_RETENTION = timedelta(days=1)


def now_utc() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class GitHubAppFlow:
    state: str
    phase: str
    account_type: str
    organization: str | None
    return_url: str | None
    app_id: str | None
    app_slug: str | None
    app_private_key: str | None
    installation_id: str | None
    created_at: str
    expires_at: str
    used_at: str | None


@dataclass(frozen=True)
class GitHubConnectionRecord:
    organization: str | None
    app_id: str | None
    app_slug: str | None
    installation_id: str | None
    repository_selection: str | None
    permissions: dict[str, str]
    repositories_count: int | None
    status: str
    error: str | None
    verified_at: str | None
    updated_at: str

    def public(self) -> dict[str, object]:
        return {
            "state": self.status,
            "organization": self.organization,
            "app_id": self.app_id,
            "app_slug": self.app_slug,
            "installation_id": self.installation_id,
            "repository_selection": self.repository_selection,
            "permissions": dict(self.permissions),
            "repositories_count": self.repositories_count,
            "verified_at": self.verified_at,
            "error": self.error,
            "updated_at": self.updated_at,
        }


class GitHubConnectionStore:
    """Durable connection metadata and one-time manifest/install flows."""

    def __init__(self, database: FactoryDatabase | str | Path):
        self.database = FactoryDatabase.coerce(database)
        self.database.register_schema("github_app_connection", _SCHEMA)

    # -- flows ------------------------------------------------------------------------------------------------
    def create_manifest_flow(
        self,
        account_type: str,
        organization: str | None,
        return_url: str | None,
        *,
        now: datetime | None = None,
        ttl: timedelta = FLOW_TTL,
    ) -> GitHubAppFlow:
        stamp = now or now_utc()
        state = secrets.token_urlsafe(24)
        expires = iso(stamp + ttl)
        created = iso(stamp)
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO github_app_flows "
                "(state, phase, account_type, organization, return_url, created_at, expires_at) "
                "VALUES (?, 'manifest', ?, ?, ?, ?, ?)",
                (state, account_type, organization, return_url, created, expires),
            )
        return GitHubAppFlow(
            state=state, phase="manifest", account_type=account_type,
            organization=organization, return_url=return_url, app_id=None, app_slug=None,
            app_private_key=None, installation_id=None, created_at=created,
            expires_at=expires, used_at=None,
        )

    def create_install_flow(
        self,
        *,
        account_type: str,
        organization: str | None,
        return_url: str | None,
        app_id: str,
        app_slug: str,
        app_private_key: str,
        now: datetime | None = None,
        ttl: timedelta = FLOW_TTL,
    ) -> GitHubAppFlow:
        stamp = now or now_utc()
        state = secrets.token_urlsafe(24)
        expires = iso(stamp + ttl)
        created = iso(stamp)
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO github_app_flows "
                "(state, phase, account_type, organization, return_url, app_id, app_slug, "
                "app_private_key, created_at, expires_at) VALUES (?, 'install', ?, ?, ?, ?, ?, ?, ?, ?)",
                (state, account_type, organization, return_url, app_id, app_slug,
                 app_private_key, created, expires),
            )
        return GitHubAppFlow(
            state=state, phase="install", account_type=account_type,
            organization=organization, return_url=return_url, app_id=app_id,
            app_slug=app_slug, app_private_key=app_private_key, installation_id=None,
            created_at=created, expires_at=expires, used_at=None,
        )

    def get_flow(self, state: str, *, now: datetime | None = None) -> GitHubAppFlow | None:
        if not state or len(state) > 256:
            return None
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT * FROM github_app_flows WHERE state = ?", (state,)
            ).fetchone()
        if row is None:
            return None
        return self._flow(row)

    def consume_flow(
        self, state: str, phase: str, *, now: datetime | None = None
    ) -> GitHubAppFlow | None:
        """Atomically mark a matching unexpired flow used; a replay or concurrent use gets None."""
        if not state or len(state) > 256:
            return None
        stamp = now or now_utc()
        stamp_iso = iso(stamp)
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE github_app_flows SET used_at = ? "
                "WHERE state = ? AND phase = ? AND used_at IS NULL AND expires_at > ?",
                (stamp_iso, state, phase, stamp_iso),
            )
            if cursor.rowcount != 1:
                return None
            row = connection.execute(
                "SELECT * FROM github_app_flows WHERE state = ?", (state,)
            ).fetchone()
        return self._flow(row) if row is not None else None

    def pending_flow(self, *, now: datetime | None = None) -> GitHubAppFlow | None:
        """The newest live pending flow, expired flows are pruned first."""
        stamp = now or now_utc()
        stamp_iso = iso(stamp)
        with self.database.transaction() as connection:
            connection.execute(
                "DELETE FROM github_app_flows WHERE expires_at <= ? OR "
                "used_at IS NOT NULL AND created_at < ?",
                (stamp_iso, iso(stamp - FLOW_RETENTION)),
            )
            row = connection.execute(
                "SELECT * FROM github_app_flows WHERE used_at IS NULL AND expires_at > ? "
                "ORDER BY created_at DESC LIMIT 1",
                (stamp_iso,),
            ).fetchone()
        return self._flow(row) if row is not None else None

    # -- connection -------------------------------------------------------------------------------------------
    def connection(self) -> GitHubConnectionRecord | None:
        with self.database.read() as db:
            row = db.execute("SELECT * FROM github_app_connection WHERE id = 1").fetchone()
        return self._connection(row) if row is not None else None

    def save_connection(
        self,
        *,
        organization: str,
        app_id: str,
        app_slug: str | None,
        installation_id: str,
        repository_selection: str,
        permissions: dict[str, str],
        repositories_count: int | None,
        now: datetime | None = None,
    ) -> GitHubConnectionRecord:
        stamp = iso(now or now_utc())
        with self.database.transaction() as db:
            db.execute(
                "INSERT INTO github_app_connection "
                "(id, organization, app_id, app_slug, installation_id, repository_selection, "
                "permissions_json, repositories_count, status, error, verified_at, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?, ?, ?, 'connected', NULL, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET organization=excluded.organization, app_id=excluded.app_id, "
                "app_slug=excluded.app_slug, installation_id=excluded.installation_id, "
                "repository_selection=excluded.repository_selection, permissions_json=excluded.permissions_json, "
                "repositories_count=excluded.repositories_count, status='connected', error=NULL, "
                "verified_at=excluded.verified_at, updated_at=excluded.updated_at",
                (organization, app_id, app_slug, installation_id, repository_selection,
                 json.dumps(permissions, sort_keys=True), repositories_count, stamp, stamp),
            )
        return self.connection()  # type: ignore[return-value]

    def mark_error(self, message: str, *, now: datetime | None = None) -> GitHubConnectionRecord | None:
        stamp = iso(now or now_utc())
        with self.database.transaction() as db:
            db.execute(
                "UPDATE github_app_connection SET status = 'error', error = ?, updated_at = ? WHERE id = 1",
                (message[:500], stamp),
            )
        return self.connection()

    def clear(self) -> bool:
        with self.database.transaction() as db:
            db.execute("DELETE FROM github_app_connection WHERE id = 1")
            cursor = db.execute("DELETE FROM github_app_flows")
        return cursor.rowcount > 0

    @staticmethod
    def _flow(row) -> GitHubAppFlow:
        return GitHubAppFlow(
            state=str(row["state"]),
            phase=str(row["phase"]),
            account_type=str(row["account_type"]),
            organization=row["organization"],
            return_url=row["return_url"],
            app_id=row["app_id"],
            app_slug=row["app_slug"],
            app_private_key=row["app_private_key"],
            installation_id=row["installation_id"],
            created_at=str(row["created_at"]),
            expires_at=str(row["expires_at"]),
            used_at=row["used_at"],
        )

    @staticmethod
    def _connection(row) -> GitHubConnectionRecord:
        try:
            permissions = json.loads(row["permissions_json"] or "{}")
        except (TypeError, ValueError):
            permissions = {}
        if not isinstance(permissions, dict):
            permissions = {}
        return GitHubConnectionRecord(
            organization=row["organization"],
            app_id=row["app_id"],
            app_slug=row["app_slug"],
            installation_id=row["installation_id"],
            repository_selection=row["repository_selection"],
            permissions={str(key): str(value) for key, value in permissions.items()},
            repositories_count=row["repositories_count"],
            status=str(row["status"]),
            error=row["error"],
            verified_at=row["verified_at"],
            updated_at=str(row["updated_at"]),
        )


def default_connection_store() -> GitHubConnectionStore:
    from sandbox.apps._store import get_default_store

    return GitHubConnectionStore(get_default_store().database)
