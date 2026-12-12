"""Legacy JSON import and online SQLite hot backup/restore helpers."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from ._github_repos import RepositoryCatalogCache
from ._models import FactoryAppRecord, LaunchRequestRecord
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
    from sandbox.claude_login._models import AttemptIndex as ClaudeAttemptIndex, Record as ClaudeRecord
    from sandbox.issues._models import IssueDraft
    from sandbox.quotas._models import QuotaState

    root = Path(src_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Legacy state directory not found: {root}")

    counts = {
        "apps": 0,
        "launches": 0,
        "issue_drafts": 0,
        "codex_records": 0,
        "codex_attempts": 0,
        "claude_records": 0,
        "claude_attempts": 0,
        "singletons": 0,
    }

    with store._tx() as conn:
        for path in sorted((root / "apps").glob("*.json")) if (root / "apps").is_dir() else []:
            app = _read_legacy_json(path, FactoryAppRecord)
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO apps (
                    app_id, slug, status, testing, sandbox_id,
                    latest_request_id, dev_port, created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app.app_id,
                    app.slug,
                    app.status,
                    int(bool(app.testing)),
                    app.sandbox_id,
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

        for provider, record_cls, index_cls in (("claude", ClaudeRecord, ClaudeAttemptIndex),):
            records_dir = root / provider
            for path in sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []:
                rec = _read_legacy_json(path, record_cls)
                cur = conn.execute(f"INSERT OR IGNORE INTO {provider}_records (record_key, lease, lease_until, publication_digest, data_json) VALUES (?, ?, ?, ?, ?)",
                    (path.stem, rec.lease, rec.lease_until.isoformat() if rec.lease_until else None, rec.publication_digest, rec.model_dump_json()))
                counts[f"{provider}_records"] += cur.rowcount
            attempts_dir = root / f"{provider}-attempts"
            for path in sorted(attempts_dir.glob("*.json")) if attempts_dir.is_dir() else []:
                idx = _read_legacy_json(path, index_cls)
                cur = conn.execute(f"INSERT OR IGNORE INTO {provider}_attempts (attempt_id, record_key, label, data_json) VALUES (?, ?, ?, ?)",
                    (path.stem, idx.record_key, idx.label, idx.model_dump_json()))
                counts[f"{provider}_attempts"] += cur.rowcount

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


def _create_private(path: Path) -> None:
    """Create an empty file that only its owner can read, with that mode from the first moment it exists."""
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


def _write_private(target: Path, data: bytes) -> None:
    """Write ``data`` to ``target`` through a 0600 temporary file, so the target is never half-written or readable."""
    tmp_path = target.with_name(f"{target.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        _create_private(tmp_path)
        with open(tmp_path, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def backup_database(db_path: Path, dest_path: Path | str) -> Path:
    """Creates a consistent online hot backup of db_path using SQLite backup API.

    The backup holds every credential in the store, so the file is created with mode 0600 and never has a wider one.
    """
    target = Path(dest_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        _create_private(tmp_path)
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


def _serialize_snapshot(conn: sqlite3.Connection, db_path: Path) -> bytes:
    """Return the in-memory snapshot as SQLite file bytes.

    SQLite builds with ``Connection.serialize()`` (Python 3.11+ with the serialization
    extension) keep the snapshot entirely in memory. A build without it writes the
    snapshot to a private 0600 file (RAM-backed via /dev/shm when present), reads it,
    and unlinks it immediately.
    """
    if hasattr(conn, "serialize"):
        return bytes(conn.serialize())
    directory = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None
    with tempfile.NamedTemporaryFile(
        prefix="factory-state-snapshot-", suffix=".db", dir=directory, delete=False
    ) as handle:
        path = Path(handle.name)
    try:
        dst = sqlite3.connect(path)
        try:
            conn.backup(dst)
            _verify_sqlite_integrity(dst, db_path)
        finally:
            dst.close()
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def backup_database_encrypted(db_path: Path, dest_path: Path | str, passphrase: str) -> Path:
    """The same backup as an age file for ``passphrase``. The plaintext snapshot is in memory where supported."""
    from sandbox.age_passphrase import check_passphrase, encrypt

    check_passphrase(passphrase)
    target = Path(dest_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path, timeout=10.0)
    try:
        src.execute("PRAGMA busy_timeout = 10000")
        snapshot = sqlite3.connect(":memory:")
        try:
            src.backup(snapshot)
            _verify_sqlite_integrity(snapshot, Path(db_path))
            plain = _serialize_snapshot(snapshot, Path(db_path))
            # SQLite's backup preserves the source WAL header even in :memory:. A deserialized in-memory
            # database cannot open WAL sidecars, so mark this complete snapshot as rollback-journal format.
            # Bytes 18 and 19 are SQLite's file-format read/write versions (1 = rollback, 2 = WAL).
            plain = plain[:18] + b"\x01\x01" + plain[20:]
        finally:
            snapshot.close()
    finally:
        src.close()
    _write_private(target, encrypt(bytes(plain), passphrase))
    return target


def is_encrypted_backup(path: Path | str) -> bool:
    """True when the file is a passphrase-encrypted backup rather than a plain SQLite database."""
    from sandbox.age_passphrase import looks_encrypted

    source = Path(path)
    if not source.is_file():
        return False
    with open(source, "rb") as handle:
        return looks_encrypted(handle.read(64))


def _open_plain_snapshot(plain: bytes) -> sqlite3.Connection:
    """Open decrypted SQLite bytes from a private 0600 file that is unlinked immediately.

    Used where the SQLite build lacks ``Connection.deserialize()``. The file is
    RAM-backed via /dev/shm when present, so the plaintext snapshot is not left on disk.
    """
    directory = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None
    fd, name = tempfile.mkstemp(prefix="factory-state-restore-", suffix=".db", dir=directory)
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(plain)
        conn = sqlite3.connect(path, timeout=10.0)
        try:
            _verify_sqlite_integrity(conn, path)
        except Exception:
            conn.close()
            raise
    finally:
        path.unlink(missing_ok=True)
    return conn


def _open_backup(source: Path, passphrase: str | None) -> sqlite3.Connection:
    """A connection to the backup: the file itself, or an in-memory copy of an encrypted file after decrypting it."""
    if not is_encrypted_backup(source):
        return sqlite3.connect(source, timeout=10.0)
    from sandbox.age_passphrase import NotDecryptable, decrypt

    if not passphrase:
        raise NotDecryptable("This backup is encrypted. Provide its passphrase.")
    plain = decrypt(source.read_bytes(), passphrase)
    try:
        if hasattr(sqlite3.Connection, "deserialize"):
            conn = sqlite3.connect(":memory:")
            try:
                conn.deserialize(plain)
            except sqlite3.Error:
                conn.close()
                raise
            return conn
        return _open_plain_snapshot(plain)
    except (sqlite3.Error, RuntimeError):
        raise NotDecryptable("The file could not be decrypted. Check the passphrase and that the file is intact.") from None


def restore_database(store: SqlStateMixin, src_path: Path | str, passphrase: str | None = None) -> None:
    """Verifies a SQLite backup file, plain or encrypted, and atomically restores it into store.db_path."""
    source = Path(src_path)
    if not source.is_file():
        raise FileNotFoundError(f"Backup file not found: {source}")

    with store._lock:
        src = _open_backup(source, passphrase)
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
        store.database.secure_files()


__all__ = [
    "backup_database",
    "backup_database_encrypted",
    "is_encrypted_backup",
    "import_json_directory",
    "restore_database",
]
