"""The Factory Host's path and SHA-256 compare-and-swap store over one `factory.db` table (ADR 0180, ADR 0211).

Every Factory record is a file path with content and a content hash. Each area of the factory (repository environment
records, the Factory Config Store) is a `FactoryRecordStore` over its own roots, so the two areas share one
implementation and one table, and each sees only its own paths. The table keeps its ADR 0180 name; removed
`projects/` rows remain untouched and unread (ADR 0246).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from sandbox.config_store import ConfigStoreHTTPError, StoredCommit, StoredFile
from sandbox.factory_db import FactoryDatabase

if TYPE_CHECKING:
    from sandbox.config_store import CentralConfigStore

RECORD_TABLE = "factory_project_records"
_RECORD_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {RECORD_TABLE} (
    path TEXT PRIMARY KEY,
    content BLOB NOT NULL,
    sha TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class ImportReport:
    imported: int = 0
    skipped: int = 0
    conflicts: tuple[str, ...] = ()


class FactoryRecordStore:
    """Files under the given root directories, with the GitHub Contents compare-and-swap contract."""

    def __init__(self, database: FactoryDatabase | str | os.PathLike[str], roots: tuple[str, ...]):
        self.database = FactoryDatabase.coerce(database)
        self.roots = roots
        self.database.register_schema(RECORD_TABLE, _RECORD_SCHEMA)

    def _validated(self, path: str, *, allow_root: bool = False) -> str:
        if not path or path.startswith("/") or "\\" in path or "\0" in path:
            raise ValueError(f"Invalid Factory record path: {path!r}")
        parts = PurePosixPath(path).parts
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"Invalid Factory record path: {path!r}")
        if not parts or parts[0] not in self.roots:
            raise ValueError(f"Factory records here are limited to {', '.join(root + '/' for root in self.roots)}.")
        if len(parts) == 1 and not allow_root:
            raise ValueError("A record path must name a file.")
        return "/".join(parts)

    def _in_roots(self) -> tuple[str, tuple[str, ...]]:
        """SQL that keeps rows under this store's roots, with its parameters."""
        clause = " OR ".join("substr(path, 1, ?) = ?" for _ in self.roots)
        params: list[str | int] = []
        for root in self.roots:
            prefix = f"{root}/"
            params.extend([len(prefix), prefix])
        return f"({clause})", tuple(params)

    def read(self, path: str) -> StoredFile | None:
        clean = self._validated(path)
        with self.database.read() as conn:
            row = conn.execute(
                f"SELECT content, sha FROM {RECORD_TABLE} WHERE path = ?",
                (clean,),
            ).fetchone()
        if row is None:
            return None
        return StoredFile(clean, bytes(row["content"]), str(row["sha"]))

    def write(
        self,
        path: str,
        content: bytes,
        message: str,
        *,
        expected_sha: str | None = None,
    ) -> StoredCommit:
        del message
        clean = self._validated(path)
        sha = hashlib.sha256(content).hexdigest()
        with self.database.transaction() as conn:
            row = conn.execute(
                f"SELECT sha FROM {RECORD_TABLE} WHERE path = ?", (clean,)
            ).fetchone()
            current = str(row["sha"]) if row is not None else None
            if expected_sha is None and current is not None:
                raise ConfigStoreHTTPError(409, {"message": "Factory record already exists."}, clean)
            if expected_sha is not None and current != expected_sha:
                raise ConfigStoreHTTPError(409, {"message": "Factory record changed."}, clean)
            conn.execute(
                f"""
                INSERT INTO {RECORD_TABLE} (path, content, sha, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    content = excluded.content,
                    sha = excluded.sha,
                    updated_at = excluded.updated_at
                """,
                (clean, content, sha, _now()),
            )
        return StoredCommit(clean, sha, sha, size=len(content))

    def upsert(self, path: str, content: bytes, message: str) -> StoredCommit:
        """Write over the current version, creating the record when it is absent."""
        current = self.read(path)
        return self.write(path, content, message, expected_sha=current.sha if current else None)

    def delete(self, path: str, expected_sha: str, message: str) -> None:
        del message
        clean = self._validated(path)
        if not expected_sha:
            raise ValueError("Deleting a Factory record requires its expected sha.")
        with self.database.transaction() as conn:
            row = conn.execute(
                f"SELECT sha FROM {RECORD_TABLE} WHERE path = ?", (clean,)
            ).fetchone()
            if row is None or str(row["sha"]) != expected_sha:
                raise ConfigStoreHTTPError(409, {"message": "Factory record changed."}, clean)
            conn.execute(f"DELETE FROM {RECORD_TABLE} WHERE path = ?", (clean,))

    def _rows(self, prefix: str | None) -> list:
        where, params = self._in_roots()
        if prefix is None:
            sql = f"SELECT path, sha, length(content) AS size FROM {RECORD_TABLE} WHERE {where} ORDER BY path"
            values: tuple = params
        else:
            sql = (
                f"SELECT path, sha, length(content) AS size FROM {RECORD_TABLE} "
                f"WHERE {where} AND substr(path, 1, ?) = ? ORDER BY path"
            )
            values = (*params, len(prefix), prefix)
        with self.database.read() as conn:
            return conn.execute(sql, values).fetchall()

    def list_directory(self, path: str) -> list[dict]:
        """Immediate children of a directory, as `{name, type}` entries; use `list_tree` for sha and size."""
        clean = self._validated(path, allow_root=True)
        prefix = f"{clean}/"
        entries: dict[str, dict] = {}
        for row in self._rows(prefix):
            rest = str(row["path"])[len(prefix):]
            name, _, tail = rest.partition("/")
            if not name or name in entries:
                continue
            entries[name] = {"name": name, "type": "dir" if tail else "file"}
        return list(entries.values())

    def list_tree(self) -> list[dict]:
        return [
            {
                "path": str(row["path"]),
                "type": "blob",
                "sha": str(row["sha"]),
                "size": int(row["size"] or 0),
            }
            for row in self._rows(None)
        ]

    def paths(self) -> Iterable[str]:
        return (str(row["path"]) for row in self._rows(None))

    def import_paths(self, config: CentralConfigStore, paths: Iterable[str]) -> ImportReport:
        """Copy each old GitHub file once, never overwriting a host record that differs, and report conflicts."""
        imported = skipped = 0
        conflicts: list[str] = []
        for path in dict.fromkeys(paths):
            stored = config.read(path)
            if stored is None:
                continue
            current = self.read(path)
            if current is None:
                self.write(path, stored.content, f"Import {path}")
                imported += 1
            elif current.content == stored.content:
                skipped += 1
            else:
                conflicts.append(path)
        return ImportReport(imported=imported, skipped=skipped, conflicts=tuple(conflicts))


__all__ = ["RECORD_TABLE", "FactoryRecordStore", "ImportReport"]
