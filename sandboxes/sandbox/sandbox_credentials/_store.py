"""Durable, revocable Factory API credentials scoped to one repository.

A Development Sandbox never receives the Dashboard login. It receives one credential whose digest is stored in
`factory.db`; the token leaves the host once, at launch, and the operator can revoke it without changing the
Dashboard password. Credentials are deliberately narrower than the operator: they name one repository and one
allowlisted set of actions.
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path

from sandbox._credential_digest import credential_digest
from sandbox.factory_db import FactoryDatabase
from sandbox.provenance import normalize_repository_identity

from ._models import SandboxCredentialScope

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sandbox_credentials (
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    repository TEXT NOT NULL,
    actions TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# Each route checks its own action. The removed `factory-test-user` action is filtered from stored rows (ADR 0259).
_ALLOWED_ACTIONS = frozenset({"project-records", "agent-feedback"})


class SandboxCredentialStore:
    """Issue, verify, list, and revoke repository-scoped sandbox credentials."""

    def __init__(self, database: FactoryDatabase | str | Path):
        self.database = FactoryDatabase.coerce(database)
        self.database.register_schema("sandbox_credentials", _SCHEMA)

    @staticmethod
    def _actions(raw: str) -> frozenset[str]:
        try:
            values = json.loads(raw)
        except ValueError:
            return frozenset()
        return frozenset(str(value) for value in values if str(value) in _ALLOWED_ACTIONS)

    def issue(
        self, repository: str | None, actions: tuple[str, ...] = ("project-records",)
    ) -> tuple[str, str]:
        """Return ``(credential_id, secret)``; the secret is never stored.

        A repository is required for ``project-records``. A feedback-only credential may omit it and stores ``""``.
        """
        requested = frozenset(actions)
        if requested - _ALLOWED_ACTIONS:
            raise ValueError("A sandbox credential supports only project-records and agent-feedback actions.")
        if not requested:
            raise ValueError("A sandbox credential needs at least one allowed action.")
        if (repository or "").strip():
            clean = normalize_repository_identity(repository)
            if clean is None:
                raise ValueError("A sandbox credential needs a fully qualified owner/repository.")
        elif "project-records" in requested:
            raise ValueError("A project-records credential needs a fully qualified owner/repository.")
        else:
            clean = ""
        credential_id, secret = secrets.token_hex(16), secrets.token_urlsafe(32)
        digest = credential_digest(credential_id, secret)
        with self.database.transaction() as connection:
            connection.execute(
                "INSERT INTO sandbox_credentials (id, digest, repository, actions) VALUES (?, ?, ?, ?)",
                (credential_id, digest, clean, json.dumps(sorted(requested))),
            )
        return credential_id, secret

    def verify(self, credential: str) -> SandboxCredentialScope | None:
        """Resolve ``<id>.<secret>`` to its repository scope, or ``None`` for a missing or revoked credential."""
        credential_id, separator, secret = credential.partition(".")
        if not separator or not credential_id or not secret:
            return None
        with self.database.read() as connection:
            row = connection.execute(
                "SELECT digest, repository, actions, revoked FROM sandbox_credentials WHERE id = ?",
                (credential_id,),
            ).fetchone()
        if row is None or int(row["revoked"]):
            return None
        expected = credential_digest(credential_id, secret)
        if not secrets.compare_digest(str(row["digest"]), expected):
            return None
        stored = str(row["repository"] or "")
        repository = normalize_repository_identity(stored) if stored else ""
        if repository is None:
            return None
        return SandboxCredentialScope(
            credential_id, repository, self._actions(str(row["actions"]))
        )

    def revoke(self, credential_id: str) -> bool:
        with self.database.transaction() as connection:
            cursor = connection.execute(
                "UPDATE sandbox_credentials SET revoked = 1 WHERE id = ?",
                (credential_id,),
            )
            return bool(cursor.rowcount)

    def list(self) -> list[dict[str, object]]:
        """Public metadata only: no digest and no secret ever leaves storage."""
        with self.database.read() as connection:
            rows = connection.execute(
                "SELECT id, repository, actions, revoked, created_at FROM sandbox_credentials ORDER BY rowid DESC"
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "repository": str(row["repository"]),
                "actions": sorted(self._actions(str(row["actions"]))),
                "revoked": bool(row["revoked"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]


def default_sandbox_credential_store() -> SandboxCredentialStore:
    from sandbox.apps._store import get_default_store

    return SandboxCredentialStore(get_default_store().database)
