"""Legacy JSON import and online SQLite hot backup/restore helpers."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import threading
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from ._github_repos import RepositoryCatalogCache
from ._models import FactoryAppRecord, LaunchRequestRecord, PrimeSandboxRecord
from ._scratchpad_cache import ScratchpadCatalogCache

if TYPE_CHECKING:
    from ._sqlite import SqlStateMixin

_TModel = TypeVar("_TModel", bound=BaseModel)


def _read_legacy_json(path: Path, model_cls: type[_TModel]) -> _TModel:
    try:
        return model_cls.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Failed parsing legacy factory state file {path}") from exc


def import_json_directory(store: SqlStateMixin, src_dir: Path | str) -> dict[str, int]:
    """Atomically and idempotently imports legacy JSON state files into SQLite.

    Existing primary keys are never overwritten so re-running migration after live
    traffic cannot regress newer records.
    """
    from sandbox.codex_login._models import AttemptIndex, Record
    from sandbox.issues._models import IssueDraft
    from sandbox.quotas._models import QuotaState

    root = Path(src_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Legacy state directory not found: {root}")

    counts = {
        "apps": 0,
        "launches": 0,
        "primes": 0,
        "issue_drafts": 0,
        "codex_records": 0,
        "codex_attempts": 0,
        "singletons": 0,
    }

    with store._tx() as conn:
        for path in sorted((root / "apps").glob("*.json")) if (root / "apps").is_dir() else []:
            app = _read_legacy_json(path, FactoryAppRecord)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO apps (
                    app_id, slug, status, testing, sandbox_id, prime_key,
                    latest_request_id, dev_port, created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app.app_id,
                    app.slug,
                    app.status,
                    int(bool(app.testing)),
                    app.sandbox_id,
                    app.prime_key,
                    app.latest_request_id,
                    app.dev_port,
                    app.created_at,
                    app.updated_at,
                    app.model_dump_json(),
                ),
            )
            counts["apps"] += cur.rowcount

        for path in sorted((root / "launches").glob("*.json")) if (root / "launches").is_dir() else []:
            launch = _read_legacy_json(path, LaunchRequestRecord)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO launches (
                    request_id, app_id, status, execution_started_at,
                    created_sandbox_id, published_sandbox_id, created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    launch.request_id,
                    launch.app_id,
                    launch.status,
                    launch.execution_started_at,
                    launch.created_sandbox_id,
                    launch.published_sandbox_id,
                    launch.created_at,
                    launch.updated_at,
                    launch.model_dump_json(),
                ),
            )
            counts["launches"] += cur.rowcount

        for path in sorted((root / "primes").glob("*.json")) if (root / "primes").is_dir() else []:
            prime = _read_legacy_json(path, PrimeSandboxRecord)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO primes (
                    prime_key, status, sandbox_id, owner_request_id, updated_at, data_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    prime.prime_key,
                    prime.status,
                    prime.sandbox_id,
                    prime.owner_request_id,
                    prime.updated_at,
                    prime.model_dump_json(),
                ),
            )
            counts["primes"] += cur.rowcount

        drafts_dir = root / "issue-drafts"
        for path in sorted(drafts_dir.glob("*.json")) if drafts_dir.is_dir() else []:
            draft = _read_legacy_json(path, IssueDraft)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO issue_drafts (
                    id, status, version, attempt_id, updated_at, data_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    draft.id,
                    draft.status,
                    draft.version,
                    draft.attempt_id,
                    draft.updated_at,
                    draft.model_dump_json(),
                ),
            )
            counts["issue_drafts"] += cur.rowcount

        codex_dir = root / "codex"
        for path in sorted(codex_dir.glob("*.json")) if codex_dir.is_dir() else []:
            rec = _read_legacy_json(path, Record)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO codex_records (
                    record_key, lease, lease_until, publication_digest, data_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    path.stem,
                    rec.lease,
                    rec.lease_until.isoformat() if rec.lease_until else None,
                    rec.publication_digest,
                    rec.model_dump_json(),
                ),
            )
            counts["codex_records"] += cur.rowcount

        attempts_dir = root / "codex-attempts"
        for path in sorted(attempts_dir.glob("*.json")) if attempts_dir.is_dir() else []:
            idx = _read_legacy_json(path, AttemptIndex)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO codex_attempts (
                    attempt_id, record_key, label, data_json
                ) VALUES (?, ?, ?, ?)
                """,
                (path.stem, idx.record_key, idx.label, idx.model_dump_json()),
            )
            counts["codex_attempts"] += cur.rowcount

        singleton_specs = (
            ("github_repos", root / "github-repos.json", RepositoryCatalogCache, ""),
            ("scratchpad_catalog", root / "scratchpad-catalog.json", ScratchpadCatalogCache, ""),
            ("quotas", root / "quotas.json", QuotaState, ""),
        )
        for name, file_path, model_cls, fallback_ts in singleton_specs:
            if not file_path.is_file():
                continue
            model = _read_legacy_json(file_path, model_cls)
            updated_at = getattr(model, "refreshed_at", None) or fallback_ts
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO singletons (name, updated_at, data_json)
                VALUES (?, ?, ?)
                """,
                (name, str(updated_at), model.model_dump_json()),
            )
            counts["singletons"] += cur.rowcount

    return counts


def _verify_sqlite_integrity(conn: sqlite3.Connection, path: Path) -> None:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    if not row or str(row[0]).lower() != "ok":
        raise RuntimeError(f"SQLite integrity_check failed for {path}: {row[0] if row else 'unknown'}")


def backup_database(db_path: Path, dest_path: Path | str) -> Path:
    """Creates a consistent online hot backup of db_path using SQLite backup API."""
    target = Path(dest_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        src = sqlite3.connect(db_path, timeout=10.0)
        try:
            src.execute("PRAGMA busy_timeout = 10000")
            dst = sqlite3.connect(tmp_path, timeout=10.0)
            try:
                src.backup(dst)
                _verify_sqlite_integrity(dst, tmp_path)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def restore_database(store: SqlStateMixin, src_path: Path | str) -> None:
    """Verifies a SQLite backup file and atomically restores it into store.db_path."""
    source = Path(src_path)
    if not source.is_file():
        raise FileNotFoundError(f"Backup file not found: {source}")

    with store._lock:
        src = sqlite3.connect(source, timeout=10.0)
        try:
            _verify_sqlite_integrity(src, source)
            store.db_path.parent.mkdir(parents=True, exist_ok=True)
            dst = sqlite3.connect(store.db_path, timeout=10.0)
            try:
                dst.execute("PRAGMA busy_timeout = 10000")
                src.backup(dst)
                _verify_sqlite_integrity(dst, store.db_path)
                dst.execute("PRAGMA journal_mode = WAL")
            finally:
                dst.close()
        finally:
            src.close()


__all__ = [
    "backup_database",
    "import_json_directory",
    "restore_database",
]
