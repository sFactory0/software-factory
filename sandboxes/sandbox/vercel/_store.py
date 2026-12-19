"""Persistence for the Vercel connection, sign-in attempts, deployment facts, and hosting links."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import re
import time
from typing import Any

from sandbox.factory_db import FactoryDatabase
from sandbox.vercel._models import parse_hosting, serialize_hosting

_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS vercel_connection (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_id TEXT NOT NULL,
    account_name TEXT,
    account_email TEXT,
    team_id TEXT,
    team_slug TEXT,
    team_name TEXT,
    teams TEXT NOT NULL DEFAULT '[]',
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    expires_at REAL NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vercel_sign_in (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    attempt TEXT,
    next_poll_at REAL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vercel_deployments (
    repo TEXT PRIMARY KEY,
    deployment_id TEXT,
    project_id TEXT,
    commit_sha TEXT,
    url TEXT,
    state TEXT,
    target TEXT,
    error TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vercel_token_refresh (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    owner TEXT NOT NULL,
    lease_until REAL NOT NULL,
    updated REAL NOT NULL
);
"""


def _migrate(conn) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(vercel_deployments)")}
    if "commit" in columns and "commit_sha" not in columns:
        conn.execute("ALTER TABLE vercel_deployments RENAME COLUMN commit TO commit_sha")


def _repo(value: str) -> str:
    clean = value.strip()
    if not _REPO.fullmatch(clean) or clean in (".", ".."):
        raise ValueError("Use a bare GitHub repository name without an owner or path.")
    return clean


def _timestamp(value: Any) -> float:
    """Reads a legacy REAL or ISO-text timestamp from the connection row."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


class VercelStore:
    """One Factory Host's Vercel connection and the latest deployment of each linked project."""

    def __init__(self, path: str | FactoryDatabase):
        self.database = FactoryDatabase.coerce(path)
        self.path = str(self.database.path)
        self.database.register_schema("vercel", _SCHEMA, migrate=_migrate)

    @staticmethod
    def _connection(row) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "account_id": row["account_id"],
            "account_name": row["account_name"],
            "account_email": row["account_email"],
            "team_id": row["team_id"],
            "team_slug": row["team_slug"],
            "team_name": row["team_name"],
            "teams": json.loads(row["teams"] or "[]"),
            "access_token": row["access_token"],
            "refresh_token": row["refresh_token"],
            "expires_at": _timestamp(row["expires_at"]),
            "updated": _timestamp(row["updated"]),
        }

    def connection(self) -> dict[str, Any] | None:
        with self.database.read() as db:
            row = db.execute("SELECT * FROM vercel_connection WHERE id = 1").fetchone()
        return self._connection(row)

    def save_connection(
        self,
        *,
        account_id: str,
        account_name: str | None,
        account_email: str | None,
        teams: list[dict[str, Any]],
        team: dict[str, Any] | None,
        access_token: str,
        refresh_token: str | None,
        expires_at: float,
    ) -> dict[str, Any]:
        now = time.time()
        with self.database.transaction() as db:
            db.execute(
                """
                INSERT INTO vercel_connection
                    (id, account_id, account_name, account_email, team_id, team_slug, team_name, teams,
                     access_token, refresh_token, expires_at, created, updated)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    account_id=excluded.account_id,
                    account_name=excluded.account_name,
                    account_email=excluded.account_email,
                    team_id=excluded.team_id,
                    team_slug=excluded.team_slug,
                    team_name=excluded.team_name,
                    teams=excluded.teams,
                    access_token=excluded.access_token,
                    refresh_token=excluded.refresh_token,
                    expires_at=excluded.expires_at,
                    updated=excluded.updated
                """,
                (
                    account_id,
                    account_name,
                    account_email,
                    (team or {}).get("id"),
                    (team or {}).get("slug"),
                    (team or {}).get("name"),
                    json.dumps(teams),
                    access_token,
                    refresh_token,
                    float(expires_at),
                    now,
                    now,
                ),
            )
            db.execute("DELETE FROM vercel_sign_in WHERE id = 1")
            db.execute("DELETE FROM vercel_token_refresh WHERE id = 1")
        return self.connection() or {}

    def set_team(self, team: dict[str, Any] | None) -> None:
        with self.database.transaction() as db:
            db.execute(
                "UPDATE vercel_connection SET team_id=?, team_slug=?, team_name=?, updated=? WHERE id=1",
                ((team or {}).get("id"), (team or {}).get("slug"), (team or {}).get("name"), time.time()),
            )

    def set_tokens(self, access_token: str, refresh_token: str | None, expires_at: float) -> None:
        with self.database.transaction() as db:
            db.execute(
                "UPDATE vercel_connection SET access_token=?, refresh_token=?, expires_at=?, updated=? WHERE id=1",
                (access_token, refresh_token, float(expires_at), time.time()),
            )
            db.execute("DELETE FROM vercel_token_refresh WHERE id = 1")

    def claim_token_refresh(
        self, owner: str, *, fresh_after: float, now: float, lease_until: float,
    ) -> tuple[str, dict[str, Any] | None]:
        """Return fresh, claimed, waiting, or missing under one short write transaction."""
        with self.database.transaction() as db:
            row = db.execute("SELECT * FROM vercel_connection WHERE id = 1").fetchone()
            connection = self._connection(row)
            if connection is None:
                return "missing", None
            if connection["expires_at"] > fresh_after:
                return "fresh", connection
            lease = db.execute("SELECT owner, lease_until FROM vercel_token_refresh WHERE id = 1").fetchone()
            if lease is not None and lease["owner"] != owner and float(lease["lease_until"]) > now:
                return "waiting", connection
            db.execute(
                """
                INSERT INTO vercel_token_refresh (id, owner, lease_until, updated)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner=excluded.owner, lease_until=excluded.lease_until, updated=excluded.updated
                """,
                (owner, float(lease_until), float(now)),
            )
            return "claimed", connection

    def commit_token_refresh(
        self,
        owner: str,
        *,
        expected_access: str,
        expected_refresh: str,
        access_token: str,
        refresh_token: str,
        expires_at: float,
    ) -> dict[str, Any] | None:
        """Save refreshed tokens if this owner still holds the lease and the tokens have not moved."""
        with self.database.transaction() as db:
            row = db.execute("SELECT * FROM vercel_connection WHERE id = 1").fetchone()
            if row is None:
                db.execute("DELETE FROM vercel_token_refresh WHERE id = 1 AND owner = ?", (owner,))
                return None
            lease = db.execute("SELECT owner FROM vercel_token_refresh WHERE id = 1").fetchone()
            if lease is None or lease["owner"] != owner:
                return self._connection(row)
            if row["access_token"] != expected_access or (row["refresh_token"] or "") != expected_refresh:
                db.execute("DELETE FROM vercel_token_refresh WHERE id = 1 AND owner = ?", (owner,))
                return self._connection(row)
            db.execute(
                "UPDATE vercel_connection SET access_token=?, refresh_token=?, expires_at=?, updated=? WHERE id=1",
                (access_token, refresh_token, float(expires_at), time.time()),
            )
            db.execute("DELETE FROM vercel_token_refresh WHERE id = 1 AND owner = ?", (owner,))
            updated = db.execute("SELECT * FROM vercel_connection WHERE id = 1").fetchone()
            return self._connection(updated)

    def release_token_refresh(self, owner: str) -> None:
        with self.database.transaction() as db:
            db.execute("DELETE FROM vercel_token_refresh WHERE id = 1 AND owner = ?", (owner,))

    def clear_connection(self) -> None:
        with self.database.transaction() as db:
            db.execute("DELETE FROM vercel_connection WHERE id = 1")
            db.execute("DELETE FROM vercel_sign_in WHERE id = 1")
            db.execute("DELETE FROM vercel_token_refresh WHERE id = 1")

    def attempt(self) -> dict[str, Any] | None:
        with self.database.read() as db:
            row = db.execute("SELECT attempt, next_poll_at FROM vercel_sign_in WHERE id = 1").fetchone()
        if row is None or not row["attempt"]:
            return None
        attempt = json.loads(row["attempt"])
        attempt["next_poll_at"] = float(row["next_poll_at"] or 0)
        return attempt

    def save_attempt(self, attempt: dict[str, Any], next_poll_at: float | None = None) -> None:
        with self.database.transaction() as db:
            db.execute(
                """
                INSERT INTO vercel_sign_in (id, attempt, next_poll_at, updated) VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET attempt=excluded.attempt,
                    next_poll_at=excluded.next_poll_at, updated=excluded.updated
                """,
                (json.dumps(attempt), float(next_poll_at or 0), time.time()),
            )

    def clear_attempt(self) -> None:
        with self.database.transaction() as db:
            db.execute("DELETE FROM vercel_sign_in WHERE id = 1")

    def latest_deployment(self, repo: str) -> dict[str, Any] | None:
        with self.database.read() as db:
            row = db.execute("SELECT * FROM vercel_deployments WHERE repo = ?", (_repo(repo),)).fetchone()
        return dict(row) if row is not None else None

    def save_deployment(self, repo: str, deployment: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        with self.database.transaction() as db:
            db.execute(
                """
                INSERT INTO vercel_deployments
                    (repo, deployment_id, project_id, commit_sha, url, state, target, error, created, updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo) DO UPDATE SET
                    deployment_id=excluded.deployment_id,
                    project_id=excluded.project_id,
                    commit_sha=excluded.commit_sha,
                    url=excluded.url,
                    state=excluded.state,
                    target=excluded.target,
                    error=excluded.error,
                    updated=excluded.updated
                """,
                (
                    _repo(repo),
                    deployment.get("id"),
                    deployment.get("project_id"),
                    deployment.get("commit"),
                    deployment.get("url"),
                    deployment.get("state"),
                    deployment.get("target"),
                    deployment.get("error"),
                    deployment.get("created") or now,
                    now,
                ),
            )
        return self.latest_deployment(repo) or {}

    def clear_deployment(self, repo: str) -> None:
        with self.database.transaction() as db:
            db.execute("DELETE FROM vercel_deployments WHERE repo = ?", (_repo(repo),))


class VercelHostingStore:
    """The Project Store link at ``projects/<repo>/vercel.yml``."""

    def __init__(self, records):
        self.records = records

    @staticmethod
    def path(repo: str) -> str:
        return f"projects/{_repo(repo)}/vercel.yml"

    def read(self, repo: str) -> dict[str, Any] | None:
        stored = self.records.read(self.path(repo))
        return parse_hosting(stored.content) if stored is not None else None

    def write(self, repo: str, record: dict[str, Any]) -> dict[str, Any]:
        self.records.upsert(self.path(repo), serialize_hosting(record), f"Link {repo} to Vercel hosting")
        return self.read(repo) or {}

    def delete(self, repo: str) -> bool:
        stored = self.records.read(self.path(repo))
        if stored is None:
            return False
        self.records.delete(self.path(repo), stored.sha, f"Unlink {repo} from Vercel hosting")
        return True
