"""Records, revisions and the change log in the Secrets Store (ADR 0241).

Every record is one age-ciphertext row keyed by repository, kind and name. A write states the revision
it read; a stale revision is refused, so two editors cannot overwrite each other silently. The change
log records who changed what and when, never a value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import sqlite3

from sandbox.factory_db import FactoryDatabase

from secrets_store_api import _crypto
from secrets_store_api._schema import SCHEMA_NAME, SCHEMA_SQL, record_kind, record_name


class RevisionConflict(Exception):
    """The caller's expected revision is not the stored one."""

    def __init__(self, current: int | None) -> None:
        super().__init__("The record changed since it was read.")
        self.current = current


class RecordNotFound(LookupError):
    """No record exists under that repository, kind and name."""


@dataclass(frozen=True)
class StoredRecord:
    revision: int
    ciphertext: bytes


@dataclass(frozen=True)
class RecordMeta:
    kind: str
    name: str
    revision: int
    updated_at: str


@dataclass(frozen=True)
class ChangeEntry:
    id: int
    repository: str
    kind: str
    name: str
    action: str
    actor: str
    at: str
    detail: str


def _now() -> str:
    return datetime.now(UTC).isoformat()


def append_change(
    conn: sqlite3.Connection,
    *,
    repository: str,
    kind: str,
    name: str,
    action: str,
    actor: str,
    detail: str = "",
) -> None:
    """Write one change-log row inside the caller's transaction; the detail never carries a value."""
    conn.execute(
        "INSERT INTO change_log (repository, kind, path, action, actor, at, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (repository, kind, name, action, actor, _now(), detail),
    )


class SecretsStore:
    """The Secrets Store file: one database, one owner, opened through the shared SQLite policy."""

    def __init__(self, database: FactoryDatabase) -> None:
        self.database = database
        database.register_schema(SCHEMA_NAME, SCHEMA_SQL)

    def list_repositories(self) -> list[tuple[str, dict[str, int]]]:
        with self.database.read() as conn:
            names = [row[0] for row in conn.execute("SELECT repository FROM repositories ORDER BY repository")]
            counts: dict[str, dict[str, int]] = {name: {} for name in names}
            for repository, kind, count in conn.execute(
                "SELECT repository, kind, COUNT(*) FROM records GROUP BY repository, kind"
            ):
                counts.setdefault(repository, {})[kind] = count
        return [(name, counts.get(name, {})) for name in names]

    def list_records(self, repository: str) -> list[RecordMeta]:
        with self.database.read() as conn:
            rows = conn.execute(
                "SELECT kind, path, revision, updated_at FROM records WHERE repository = ? ORDER BY kind, path",
                (repository,),
            ).fetchall()
        return [RecordMeta(kind=row[0], name=row[1], revision=row[2], updated_at=row[3]) for row in rows]

    def get(self, repository: str, kind: str, name: str) -> StoredRecord | None:
        with self.database.read() as conn:
            row = conn.execute(
                "SELECT revision, ciphertext FROM records WHERE repository = ? AND kind = ? AND path = ?",
                (repository, record_kind(kind), record_name(name)),
            ).fetchone()
        return None if row is None else StoredRecord(revision=row[0], ciphertext=bytes(row[1]))

    def iter_ciphertexts(self) -> list[tuple[str, str, str, bytes]]:
        with self.database.read() as conn:
            rows = conn.execute(
                "SELECT repository, kind, path, ciphertext FROM records ORDER BY repository, kind, path"
            ).fetchall()
        return [(row[0], row[1], row[2], bytes(row[3])) for row in rows]

    def has_records(self) -> bool:
        with self.database.read() as conn:
            return conn.execute("SELECT 1 FROM records LIMIT 1").fetchone() is not None

    def write(
        self,
        repository: str,
        kind: str,
        name: str,
        plaintext: bytes,
        *,
        recipient: str,
        expected_revision: int | None,
        actor: str,
        action: str = "update",
        detail: str = "",
    ) -> int:
        """Store the plaintext encrypted to the recipient; `expected_revision` None means create only."""
        record_kind(kind)
        record_name(name)
        ciphertext = _crypto.encrypt(plaintext, recipient)
        return self._write_ciphertext(
            repository,
            kind,
            name,
            ciphertext,
            expected_revision=expected_revision,
            actor=actor,
            action=action,
            detail=detail,
        )

    def write_ciphertext(
        self,
        repository: str,
        kind: str,
        name: str,
        ciphertext: bytes,
        *,
        expected_revision: int | None,
        actor: str,
        action: str = "update",
        detail: str = "",
    ) -> int:
        """Store ciphertext that a caller already encrypted. The caller must verify it opens with the active key."""
        record_kind(kind)
        record_name(name)
        return self._write_ciphertext(
            repository,
            kind,
            name,
            ciphertext,
            expected_revision=expected_revision,
            actor=actor,
            action=action,
            detail=detail,
        )

    def _write_ciphertext(
        self,
        repository: str,
        kind: str,
        name: str,
        ciphertext: bytes,
        *,
        expected_revision: int | None,
        actor: str,
        action: str,
        detail: str,
    ) -> int:
        now = _now()
        with self.database.transaction() as conn:
            row = conn.execute(
                "SELECT revision FROM records WHERE repository = ? AND kind = ? AND path = ?",
                (repository, kind, name),
            ).fetchone()
            current = None if row is None else row[0]
            if current != expected_revision:
                raise RevisionConflict(current)
            revision = (current or 0) + 1
            conn.execute(
                "INSERT OR IGNORE INTO repositories (repository, created_at) VALUES (?, ?)", (repository, now)
            )
            conn.execute(
                "INSERT INTO records (repository, kind, path, ciphertext, revision, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (repository, kind, path) DO UPDATE SET "
                "ciphertext = excluded.ciphertext, revision = excluded.revision, updated_at = excluded.updated_at",
                (repository, kind, name, ciphertext, revision, now),
            )
            if action == "update":
                action = "update" if current is not None else "create"
            append_change(
                conn,
                repository=repository,
                kind=kind,
                name=name,
                action=action,
                actor=actor,
                detail=f"revision {revision}" + (f"; {detail}" if detail else ""),
            )
        return revision

    def delete(self, repository: str, kind: str, name: str, *, expected_revision: int, actor: str) -> None:
        record_kind(kind)
        record_name(name)
        with self.database.transaction() as conn:
            row = conn.execute(
                "SELECT revision FROM records WHERE repository = ? AND kind = ? AND path = ?",
                (repository, kind, name),
            ).fetchone()
            if row is None:
                raise RecordNotFound(name)
            if row[0] != expected_revision:
                raise RevisionConflict(row[0])
            conn.execute(
                "DELETE FROM records WHERE repository = ? AND kind = ? AND path = ?", (repository, kind, name)
            )
            append_change(
                conn, repository=repository, kind=kind, name=name, action="delete", actor=actor, detail=""
            )

    def log(self, action: str, actor: str, *, repository: str = "", kind: str = "", name: str = "", detail: str = "") -> None:
        with self.database.transaction() as conn:
            append_change(
                conn, repository=repository, kind=kind, name=name, action=action, actor=actor, detail=detail
            )

    def last_backup_at(self) -> datetime | None:
        with self.database.read() as conn:
            row = conn.execute(
                "SELECT at FROM change_log WHERE action = 'backup' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else datetime.fromisoformat(row[0])

    def changes(self, limit: int) -> list[ChangeEntry]:
        with self.database.read() as conn:
            rows = conn.execute(
                "SELECT id, repository, kind, path, action, actor, at, detail FROM change_log "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [ChangeEntry(*row) for row in rows]
