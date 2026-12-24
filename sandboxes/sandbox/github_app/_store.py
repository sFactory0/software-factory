"""Durable launch capabilities and the installation tokens they minted (ADR 0202).

A launch capability is `id.secret`. Only its digest is stored. The repository
and lifetime are fixed when it is created, and terminating the launch revokes
it. The tokens minted through it are recorded so a later cleanup can revoke
them even after this process restarts.
"""

from __future__ import annotations

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sandbox._credential_digest import credential_digest
from sandbox.factory_db import FactoryDatabase
from sandbox.provenance import normalize_repository_identity

_SCHEMA = """
CREATE TABLE IF NOT EXISTS github_launch_credentials (
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    repository TEXT NOT NULL,
    sandbox_id TEXT NOT NULL,
    backend TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    cleanup_pending INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    tokens_minted INTEGER NOT NULL DEFAULT 0,
    last_minted_at TEXT
);
CREATE TABLE IF NOT EXISTS github_launch_tokens (
    credential_id TEXT NOT NULL,
    token TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (credential_id, token)
);
"""

DEFAULT_TTL = timedelta(days=7)
CREDENTIAL_RETENTION = timedelta(days=7)


def _migrate_mint_counts(connection: sqlite3.Connection) -> None:
    """Add the per-credential mint counters to a database created before them, atomically.

    Each column is added only when it is absent. The additions and the backfill run in one transaction, so an
    interrupted start leaves the old shape or the complete new one, and the next start finishes the job. The
    counters start from the token rows still recorded, so the count is right for tokens minted before the
    upgrade. Once both columns exist, later starts change nothing, so pruned rows are never counted back.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(github_launch_credentials)")}
    additions = {
        "tokens_minted": "tokens_minted INTEGER NOT NULL DEFAULT 0",
        "last_minted_at": "last_minted_at TEXT",
    }
    missing = [definition for name, definition in additions.items() if name not in columns]
    if not missing:
        return
    # register_schema already holds the transaction; a direct caller opens its own.
    owns = not connection.in_transaction
    if owns:
        connection.execute("BEGIN IMMEDIATE")
    try:
        for definition in missing:
            connection.execute(f"ALTER TABLE github_launch_credentials ADD COLUMN {definition}")
        connection.execute(
            "UPDATE github_launch_credentials SET tokens_minted = "
            "(SELECT COUNT(*) FROM github_launch_tokens t WHERE t.credential_id = github_launch_credentials.id)"
        )
        connection.execute(
            "UPDATE github_launch_credentials SET last_minted_at = "
            "(SELECT replace(MAX(t.created_at), ' ', 'T') || 'Z' FROM github_launch_tokens t "
            "WHERE t.credential_id = github_launch_credentials.id)"
        )
    except BaseException:
        if owns:
            connection.rollback()
        raise
    if owns:
        connection.commit()


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


@dataclass(frozen=True)
class LaunchCredential:
    id: str
    repository: str
    sandbox_id: str
    backend: str
    expires_at: str
    revoked: bool
    cleanup_pending: bool
    created_at: str
    tokens_minted: int = 0
    last_minted_at: str | None = None


class GitHubLaunchStore:
    """Issue, verify, list, and revoke launch capabilities for repository access."""

    def __init__(self, database: FactoryDatabase | str | Path):
        self.database = FactoryDatabase.coerce(database)
        self.database.register_schema("github_app_launch", _SCHEMA, migrate=_migrate_mint_counts)

    def issue(
        self,
        repository: str,
        sandbox_id: str,
        *,
        backend: str = "openshell",
        ttl: timedelta = DEFAULT_TTL,
        now: datetime | None = None,
    ) -> tuple[str, str]:
        """Return ``(credential_id, secret)``; the secret is never stored."""
        clean = normalize_repository_identity(repository)
        if clean is None:
            raise ValueError("GitHub launch access needs a fully qualified owner/repository.")
        if not sandbox_id.strip():
            raise ValueError("GitHub launch access needs the sandbox it belongs to.")
        credential_id, secret = secrets.token_hex(16), secrets.token_urlsafe(32)
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO github_launch_credentials "
                "(id, digest, repository, sandbox_id, backend, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    credential_id,
                    credential_digest(credential_id, secret),
                    clean,
                    sandbox_id.strip(),
                    backend,
                    iso((now or utc_now()) + ttl),
                ),
            )
        return credential_id, secret

    def authorize(
        self, credential_id: str, secret: str, *, now: datetime | None = None
    ) -> LaunchCredential | None:
        """Resolve an unrevoked, unexpired capability, or None."""
        if not credential_id or not secret:
            return None
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT * FROM github_launch_credentials WHERE id = ?", (credential_id,)
            ).fetchone()
        credential = self._row(row) if row is not None else None
        if credential is None or credential.revoked:
            return None
        expires = parse_iso(credential.expires_at)
        if expires is None or expires <= (now or utc_now()):
            return None
        expected = credential_digest(credential_id, secret)
        with self.database.read() as connection:
            stored = connection.execute(
                "SELECT digest FROM github_launch_credentials WHERE id = ?", (credential_id,)
            ).fetchone()
        if stored is None or not secrets.compare_digest(str(stored["digest"]), expected):
            return None
        return credential

    def record_token(
        self, credential_id: str, token: str, expires_at: str, *, now: datetime | None = None
    ) -> None:
        """Keep one row for a live token and count the mint on its credential, in one transaction."""
        minted_at = iso(now or utc_now())
        with self.database.transaction() as connection:
            inserted = connection.execute(
                "INSERT OR IGNORE INTO github_launch_tokens "
                "(credential_id, token, expires_at) VALUES (?, ?, ?)",
                (credential_id, token, expires_at),
            ).rowcount
            if inserted:
                connection.execute(
                    "UPDATE github_launch_credentials SET tokens_minted = tokens_minted + 1, "
                    "last_minted_at = ? WHERE id = ?",
                    (minted_at, credential_id),
                )

    def outstanding_tokens(self, credential_id: str, *, now: datetime | None = None) -> list[str]:
        """Tokens that GitHub may still accept: recorded, unexpired, and not yet deleted after revocation."""
        with self.database.read() as connection:
            rows = connection.execute(
                "SELECT token FROM github_launch_tokens WHERE credential_id = ? "
                "AND datetime(expires_at) > datetime(?)",
                (credential_id, iso(now or utc_now())),
            ).fetchall()
        return [str(row["token"]) for row in rows]

    def delete_token(self, credential_id: str, token: str) -> None:
        """Forget a token once GitHub has revoked it; the mint count stays on the credential."""
        with self.database.transaction() as connection:
            connection.execute(
                "DELETE FROM github_launch_tokens WHERE credential_id = ? AND token = ?",
                (credential_id, token),
            )

    def rebind_sandbox(self, old_sandbox_id: str, new_sandbox_id: str) -> int:
        """Attach a launch capability to the backend's final sandbox identifier after creation."""
        if not old_sandbox_id or not new_sandbox_id or old_sandbox_id == new_sandbox_id:
            return 0
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE github_launch_credentials SET sandbox_id = ? WHERE sandbox_id = ?",
                (new_sandbox_id, old_sandbox_id),
            )
            return int(cursor.rowcount)

    def revoke(self, credential_id: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE github_launch_credentials SET revoked = 1 WHERE id = ? AND revoked = 0",
                (credential_id,),
            )
            return bool(cursor.rowcount)

    def set_cleanup_pending(self, credential_id: str, pending: bool) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE github_launch_credentials SET cleanup_pending = ? WHERE id = ?",
                (1 if pending else 0, credential_id),
            )

    def for_sandbox(self, sandbox_id: str) -> list[LaunchCredential]:
        with self.database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM github_launch_credentials WHERE sandbox_id = ? ORDER BY rowid DESC",
                (sandbox_id,),
            ).fetchall()
        return [credential for row in rows if (credential := self._row(row)) is not None]

    def list(self) -> list[dict[str, object]]:
        """Public metadata only: no digest, secret, or installation token leaves storage."""
        with self.database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM github_launch_credentials ORDER BY rowid DESC"
            ).fetchall()
        return [
            {
                "id": credential.id,
                "repository": credential.repository,
                "sandbox_id": credential.sandbox_id,
                "backend": credential.backend,
                "expires_at": credential.expires_at,
                "revoked": credential.revoked,
                "cleanup_pending": credential.cleanup_pending,
                "created_at": credential.created_at,
                "tokens_minted": credential.tokens_minted,
                "last_minted_at": credential.last_minted_at,
            }
            for row in rows
            if (credential := self._row(row)) is not None
        ]

    def pending_cleanup(self) -> list[dict[str, object]]:
        return [row for row in self.list() if row["cleanup_pending"]]

    def prune(self, *, now: datetime | None = None) -> dict[str, int]:
        """Delete token rows that can no longer revoke anything, and revoked credentials past retention.

        A token row is useless once it is revoked or its GitHub expiry has passed. A credential with a
        failed revocation (`cleanup_pending`) is kept, because its visible pending state is still needed.
        """
        moment = now or utc_now()
        with self.database.transaction() as connection:
            tokens = connection.execute(
                "DELETE FROM github_launch_tokens WHERE revoked = 1 OR datetime(expires_at) <= datetime(?)",
                (iso(moment),),
            ).rowcount
            credentials = connection.execute(
                "DELETE FROM github_launch_credentials WHERE revoked = 1 AND cleanup_pending = 0 "
                "AND datetime(created_at) < datetime(?)",
                (iso(moment - CREDENTIAL_RETENTION),),
            ).rowcount
        return {"tokens": int(tokens), "credentials": int(credentials)}

    @staticmethod
    def _row(row) -> LaunchCredential | None:
        try:
            return LaunchCredential(
                id=str(row["id"]),
                repository=str(row["repository"]),
                sandbox_id=str(row["sandbox_id"]),
                backend=str(row["backend"]),
                expires_at=str(row["expires_at"]),
                revoked=bool(row["revoked"]),
                cleanup_pending=bool(row["cleanup_pending"]),
                created_at=str(row["created_at"]),
                tokens_minted=int(row["tokens_minted"] or 0),
                last_minted_at=str(row["last_minted_at"]) if row["last_minted_at"] else None,
            )
        except Exception:  # noqa: BLE001 - a malformed historical row is not a usable credential
            return None


def default_github_launch_store() -> GitHubLaunchStore:
    from sandbox.apps._store import get_default_store

    return GitHubLaunchStore(get_default_store().database)
