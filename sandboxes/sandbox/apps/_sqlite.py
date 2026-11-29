"""SQLite connection, WAL transaction management, and domain row persistence."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator, TypeVar

from pydantic import BaseModel

from ._models import FactoryAppRecord, LaunchRequestRecord, PrimeSandboxRecord, utc_now_iso
from ._sqlite_io import backup_database, import_json_directory, restore_database

_TModel = TypeVar("_TModel", bound=BaseModel)

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
LOCAL_STATE_FALLBACK_DIR = Path.home() / ".modal" / "factory-state"
CONTAINER_DATA_DIR = Path("/app/.data")

_LOCKS_GUARD = threading.Lock()
_DB_LOCKS: dict[Path, threading.RLock] = {}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS apps (
    app_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    testing INTEGER NOT NULL DEFAULT 0,
    sandbox_id TEXT,
    prime_key TEXT,
    latest_request_id TEXT,
    dev_port INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_apps_sandbox_id ON apps(sandbox_id);
CREATE INDEX IF NOT EXISTS idx_apps_status ON apps(status);
CREATE INDEX IF NOT EXISTS idx_apps_created_at ON apps(created_at);

CREATE TABLE IF NOT EXISTS launches (
    request_id TEXT PRIMARY KEY,
    app_id TEXT NOT NULL,
    status TEXT NOT NULL,
    execution_started_at TEXT,
    created_sandbox_id TEXT,
    published_sandbox_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_launches_app_id ON launches(app_id);
CREATE INDEX IF NOT EXISTS idx_launches_status ON launches(status);
CREATE INDEX IF NOT EXISTS idx_launches_created_at ON launches(created_at);

CREATE TABLE IF NOT EXISTS primes (
    prime_key TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    sandbox_id TEXT,
    owner_request_id TEXT,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_primes_sandbox_id ON primes(sandbox_id);
CREATE INDEX IF NOT EXISTS idx_primes_status ON primes(status);
CREATE INDEX IF NOT EXISTS idx_primes_updated_at ON primes(updated_at);

CREATE TABLE IF NOT EXISTS issue_drafts (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    version INTEGER NOT NULL,
    attempt_id TEXT,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_issue_drafts_status ON issue_drafts(status);
CREATE INDEX IF NOT EXISTS idx_issue_drafts_updated_at ON issue_drafts(updated_at);

CREATE TABLE IF NOT EXISTS codex_records (
    record_key TEXT PRIMARY KEY,
    lease TEXT,
    lease_until TEXT,
    publication_digest TEXT,
    data_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS codex_attempts (
    attempt_id TEXT PRIMARY KEY,
    record_key TEXT NOT NULL,
    label TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_codex_attempts_record_key ON codex_attempts(record_key);

CREATE TABLE IF NOT EXISTS singletons (
    name TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS maintenance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    owner TEXT,
    updated_at TEXT NOT NULL
);
"""


def _get_lock_for_db(db_path: Path) -> threading.RLock:
    resolved = db_path.resolve()
    with _LOCKS_GUARD:
        lock = _DB_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _DB_LOCKS[resolved] = lock
        return lock


def resolve_state_paths(
    root_dir: Path | str | None = None,
    db_path: Path | str | None = None,
) -> tuple[Path, Path]:
    """Resolves (root_dir, db_path) for host, container, explicit, or local dev runs."""
    if db_path is not None:
        resolved_db = Path(db_path)
        resolved_root = Path(root_dir) if root_dir is not None else resolved_db.parent
        return resolved_root, resolved_db
    if root_dir is not None:
        resolved_root = Path(root_dir)
        return resolved_root, resolved_root / "factory.db"
    if os.environ.get("FACTORY_STATE_DB_PATH"):
        resolved_db = Path(os.environ["FACTORY_STATE_DB_PATH"])
        resolved_root = Path(os.environ.get("FACTORY_STATE_DIR") or resolved_db.parent)
        return resolved_root, resolved_db
    if os.environ.get("FACTORY_STATE_DIR"):
        resolved_root = Path(os.environ["FACTORY_STATE_DIR"])
        return resolved_root, resolved_root / "factory.db"
    if CONTAINER_DATA_DIR.is_dir():
        return CONTAINER_DATA_DIR, CONTAINER_DATA_DIR / "factory.db"
    return LOCAL_STATE_FALLBACK_DIR, LOCAL_STATE_FALLBACK_DIR / "factory.db"


class SqlStateMixin:
    """Shared WAL SQLite persistence and reentrant transaction helpers for FactoryStateStore."""

    root_dir: Path
    db_path: Path
    _lock: threading.RLock

    def _init_sqlite(
        self,
        root_dir: Path | str | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self.root_dir, self.db_path = resolve_state_paths(root_dir=root_dir, db_path=db_path)
        self._lock = _get_lock_for_db(self.db_path)
        self._tx_local = threading.local()
        self._ensure_schema()

    @staticmethod
    def _validate_id(record_id: str) -> str:
        if not record_id or not _ID_PATTERN.fullmatch(record_id):
            raise ValueError(f"Invalid record identifier: {record_id!r}")
        return record_id

    @staticmethod
    def _parse_model(raw: str, model_cls: type[_TModel], label: str) -> _TModel:
        try:
            return model_cls.model_validate_json(raw)
        except Exception as exc:
            raise RuntimeError(f"Failed parsing factory state {label}") from exc

    def _open_connection(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            self.db_path,
            timeout=10.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _ensure_schema(self) -> None:
        with self._lock:
            conn = self._open_connection()
            try:
                mode_row = conn.execute("PRAGMA journal_mode").fetchone()
                if not mode_row or str(mode_row[0]).lower() != "wal":
                    conn.execute("PRAGMA journal_mode = WAL")
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.executescript(_SCHEMA_SQL)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            finally:
                conn.close()

    def _before_commit(self) -> None:
        """Hook invoked right before committing a write transaction (for atomic rollback tests)."""

    @contextmanager
    def _tx(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        """Executes within a reentrant locked SQLite transaction (WAL)."""
        with self._lock:
            state = self._tx_local
            depth = getattr(state, "depth", 0)
            if depth > 0:
                if not read_only and getattr(state, "read_only", False):
                    raise RuntimeError("Cannot start a write transaction inside a read-only transaction")
                state.depth = depth + 1
                try:
                    yield state.conn
                finally:
                    state.depth = depth
                return

            conn = self._open_connection()
            conn.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
            state.conn = conn
            state.depth = 1
            state.read_only = read_only
            try:
                yield conn
            except Exception:
                conn.rollback()
                raise
            else:
                if not read_only:
                    try:
                        self._before_commit()
                    except Exception:
                        conn.rollback()
                        raise
                conn.commit()
            finally:
                state.depth = 0
                state.conn = None
                state.read_only = False
                conn.close()

    def import_json_directory(self, src_dir: Path | str) -> dict[str, int]:
        return import_json_directory(self, src_dir)

    def backup_to(self, dest_path: Path | str) -> Path:
        with self._lock:
            return backup_database(self.db_path, dest_path)

    def restore_from(self, src_path: Path | str) -> None:
        restore_database(self, src_path)

    def _db_get_app(self, conn: sqlite3.Connection, app_id: str) -> FactoryAppRecord | None:
        row = conn.execute("SELECT data_json FROM apps WHERE app_id = ?", (app_id,)).fetchone()
        return self._parse_model(row[0], FactoryAppRecord, f"app {app_id}") if row else None

    def _db_put_app(self, conn: sqlite3.Connection, app: FactoryAppRecord) -> None:
        conn.execute(
            """
            INSERT INTO apps (
                app_id, slug, status, testing, sandbox_id, prime_key,
                latest_request_id, dev_port, created_at, updated_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(app_id) DO UPDATE SET
                slug = excluded.slug,
                status = excluded.status,
                testing = excluded.testing,
                sandbox_id = excluded.sandbox_id,
                prime_key = excluded.prime_key,
                latest_request_id = excluded.latest_request_id,
                dev_port = excluded.dev_port,
                created_at = excluded.created_at,
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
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

    def _db_get_launch(self, conn: sqlite3.Connection, request_id: str) -> LaunchRequestRecord | None:
        row = conn.execute("SELECT data_json FROM launches WHERE request_id = ?", (request_id,)).fetchone()
        return self._parse_model(row[0], LaunchRequestRecord, f"launch {request_id}") if row else None

    def _db_put_launch(self, conn: sqlite3.Connection, launch: LaunchRequestRecord) -> None:
        conn.execute(
            """
            INSERT INTO launches (
                request_id, app_id, status, execution_started_at,
                created_sandbox_id, published_sandbox_id, created_at, updated_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(request_id) DO UPDATE SET
                app_id = excluded.app_id,
                status = excluded.status,
                execution_started_at = excluded.execution_started_at,
                created_sandbox_id = excluded.created_sandbox_id,
                published_sandbox_id = excluded.published_sandbox_id,
                created_at = excluded.created_at,
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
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

    def _db_get_prime(self, conn: sqlite3.Connection, prime_key: str) -> PrimeSandboxRecord | None:
        row = conn.execute("SELECT data_json FROM primes WHERE prime_key = ?", (prime_key,)).fetchone()
        return self._parse_model(row[0], PrimeSandboxRecord, f"prime {prime_key}") if row else None

    def _db_put_prime(self, conn: sqlite3.Connection, prime: PrimeSandboxRecord) -> None:
        conn.execute(
            """
            INSERT INTO primes (
                prime_key, status, sandbox_id, owner_request_id, updated_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(prime_key) DO UPDATE SET
                status = excluded.status,
                sandbox_id = excluded.sandbox_id,
                owner_request_id = excluded.owner_request_id,
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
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

    def _db_get_singleton(self, conn: sqlite3.Connection, name: str, model_cls: type[_TModel]) -> _TModel | None:
        row = conn.execute("SELECT data_json FROM singletons WHERE name = ?", (name,)).fetchone()
        return self._parse_model(row[0], model_cls, f"singleton {name}") if row else None

    def _db_put_singleton(
        self,
        conn: sqlite3.Connection,
        name: str,
        model: BaseModel,
        *,
        updated_at: str | None = None,
    ) -> None:
        ts = updated_at or str(getattr(model, "refreshed_at", None) or utc_now_iso())
        conn.execute(
            """
            INSERT INTO singletons (name, updated_at, data_json)
            VALUES (?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                updated_at = excluded.updated_at,
                data_json = excluded.data_json
            """,
            (name, ts, model.model_dump_json()),
        )

    def _db_get_codex_record(self, conn: sqlite3.Connection, key: str) -> Any | None:
        from sandbox.codex_login._models import Record

        row = conn.execute("SELECT data_json FROM codex_records WHERE record_key = ?", (key,)).fetchone()
        return self._parse_model(row[0], Record, f"codex {key}") if row else None

    def _db_put_codex_record(self, conn: sqlite3.Connection, key: str, record: Any) -> None:
        conn.execute(
            """
            INSERT INTO codex_records (record_key, lease, lease_until, publication_digest, data_json)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(record_key) DO UPDATE SET
                lease = excluded.lease,
                lease_until = excluded.lease_until,
                publication_digest = excluded.publication_digest,
                data_json = excluded.data_json
            """,
            (
                key,
                record.lease,
                record.lease_until.isoformat() if record.lease_until else None,
                record.publication_digest,
                record.model_dump_json(),
            ),
        )

    def _db_get_codex_attempt(self, conn: sqlite3.Connection, attempt_id: str) -> Any | None:
        from sandbox.codex_login._models import AttemptIndex

        row = conn.execute("SELECT data_json FROM codex_attempts WHERE attempt_id = ?", (attempt_id,)).fetchone()
        return self._parse_model(row[0], AttemptIndex, f"codex-attempt {attempt_id}") if row else None

    def _db_put_codex_attempt(self, conn: sqlite3.Connection, attempt_id: str, index: Any) -> None:
        conn.execute(
            """
            INSERT INTO codex_attempts (attempt_id, record_key, label, data_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(attempt_id) DO UPDATE SET
                record_key = excluded.record_key,
                label = excluded.label,
                data_json = excluded.data_json
            """,
            (attempt_id, index.record_key, index.label, index.model_dump_json()),
        )

    def get_maintenance_owner(self) -> str | None:
        with self._tx(read_only=True) as conn:
            row = conn.execute("SELECT owner FROM maintenance WHERE id = 1").fetchone()
            return str(row[0]) if row and row[0] is not None else None

    def close_maintenance_gate(self, owner: str) -> None:
        with self._tx() as conn:
            row = conn.execute("SELECT owner FROM maintenance WHERE id = 1").fetchone()
            current = row[0] if row else None
            if current not in (None, owner):
                raise RuntimeError(f"Maintenance is owned by deployment {current}.")
            conn.execute(
                """
                INSERT INTO maintenance (id, owner, updated_at) VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET owner = excluded.owner, updated_at = excluded.updated_at
                """,
                (owner, utc_now_iso()),
            )

    def open_maintenance_gate(self, owner: str) -> None:
        with self._tx() as conn:
            row = conn.execute("SELECT owner FROM maintenance WHERE id = 1").fetchone()
            current = row[0] if row else None
            if current != owner:
                raise RuntimeError("Cannot release another deployment's maintenance window.")
            conn.execute(
                """
                INSERT INTO maintenance (id, owner, updated_at) VALUES (1, NULL, ?)
                ON CONFLICT(id) DO UPDATE SET owner = NULL, updated_at = excluded.updated_at
                """,
                (utc_now_iso(),),
            )
