"""Factory database facade and domain row persistence for FactoryStateStore."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Iterator, TypeVar

from pydantic import BaseModel

from sandbox.factory_db import FactoryDatabase

from ._models import FactoryAppRecord, LaunchRequestRecord, utc_now_iso
from ._sqlite_io import backup_database, backup_database_encrypted, import_json_directory, restore_database

_TModel = TypeVar("_TModel", bound=BaseModel)

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
LOCAL_STATE_FALLBACK_DIR = Path.home() / ".software-factory"
CONTAINER_DATA_DIR = Path("/app/.data")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS apps (
    app_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    testing INTEGER NOT NULL DEFAULT 0,
    sandbox_id TEXT,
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

-- Prime Sandboxes were retired by ADR 0121.
DROP TABLE IF EXISTS primes;

CREATE TABLE IF NOT EXISTS sandbox_features (
    sandbox_id TEXT PRIMARY KEY,
    profile TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sandbox_features_created_at ON sandbox_features(created_at);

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

CREATE TABLE IF NOT EXISTS singletons (
    name TEXT PRIMARY KEY,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS openshell_launches (
    launch_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_openshell_launches_status ON openshell_launches(status);
CREATE INDEX IF NOT EXISTS idx_openshell_launches_updated_at ON openshell_launches(updated_at);

CREATE TABLE IF NOT EXISTS docker_launches (
    launch_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_docker_launches_status ON docker_launches(status);
CREATE INDEX IF NOT EXISTS idx_docker_launches_updated_at ON docker_launches(updated_at);

CREATE TABLE IF NOT EXISTS modal_launches (
    launch_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_modal_launches_status ON modal_launches(status);
CREATE INDEX IF NOT EXISTS idx_modal_launches_updated_at ON modal_launches(updated_at);

CREATE TABLE IF NOT EXISTS sandbox_terminations (
    sandbox_id TEXT PRIMARY KEY,
    backend TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sandbox_terminations_backend ON sandbox_terminations(backend);
CREATE INDEX IF NOT EXISTS idx_sandbox_terminations_updated_at ON sandbox_terminations(updated_at);

CREATE TABLE IF NOT EXISTS maintenance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    owner TEXT,
    updated_at TEXT NOT NULL
);
"""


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
    if os.environ.get("FACTORY_DATA_DIR"):
        resolved_root = Path(os.environ["FACTORY_DATA_DIR"]).expanduser()
        return resolved_root, resolved_root / "factory.db"
    if CONTAINER_DATA_DIR.is_dir():
        return CONTAINER_DATA_DIR, CONTAINER_DATA_DIR / "factory.db"
    return LOCAL_STATE_FALLBACK_DIR, LOCAL_STATE_FALLBACK_DIR / "factory.db"


def resolve_cli_db_path(explicit: str | Path | None = None) -> Path:
    """The database a host-side CLI command edits: the explicit path, else FACTORY_STATE_* or FACTORY_DATA_DIR.

    No existence-based default: a directory on disk never selects a factory (issue #765, acceptance 8). With none of
    those set, the command refuses rather than falling back to a directory that exists.
    """
    if explicit:
        return Path(explicit)
    if not any(os.environ.get(name) for name in ("FACTORY_STATE_DB_PATH", "FACTORY_STATE_DIR", "FACTORY_DATA_DIR")):
        raise RuntimeError(
            "Refusing to pick a factory database: set FACTORY_DATA_DIR to this stack's .data directory "
            "(or FACTORY_STATE_DIR / FACTORY_STATE_DB_PATH)."
        )
    return resolve_state_paths()[1]


class SqlStateMixin:
    """Shared WAL SQLite persistence and reentrant transaction helpers for FactoryStateStore."""

    root_dir: Path
    db_path: Path
    database: FactoryDatabase
    _lock: threading.RLock

    def _init_sqlite(
        self,
        root_dir: Path | str | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self.root_dir, self.db_path = resolve_state_paths(root_dir=root_dir, db_path=db_path)
        self.database = FactoryDatabase(self.db_path)
        self.database.register_schema("factory_state", _SCHEMA_SQL, migrate=self._drop_retired_columns)
        from sandbox.apps._retirement import retire_removed_features

        retire_removed_features(self.database, self.root_dir)
        self._lock = self.database.lock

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

    @staticmethod
    def _drop_retired_columns(conn: sqlite3.Connection) -> None:
        """Removes the `apps.prime_key` column that databases created before ADR 0121 still carry."""
        if any(row[1] == "prime_key" for row in conn.execute("PRAGMA table_info(apps)")):
            try:
                conn.execute("ALTER TABLE apps DROP COLUMN prime_key")
            except sqlite3.OperationalError:
                pass  # SQLite older than 3.35: the unused column is harmless because inserts name their columns

    def _before_commit(self) -> None:
        """Hook invoked right before committing a write transaction (for atomic rollback tests)."""

    @contextmanager
    def _tx(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        """Executes within a reentrant locked SQLite transaction (WAL)."""
        with self.database.transaction(read_only=read_only, before_commit=self._before_commit) as conn:
            yield conn

    def import_json_directory(self, src_dir: Path | str) -> dict[str, int]:
        return import_json_directory(self, src_dir)

    def backup_to(self, dest_path: Path | str, passphrase: str | None = None) -> Path:
        """A 0600 backup file; with a passphrase it is an age file, otherwise plain SQLite holding every credential."""
        with self._lock:
            if passphrase is None:
                return backup_database(self.db_path, dest_path)
            return backup_database_encrypted(self.db_path, dest_path, passphrase)

    def restore_from(self, src_path: Path | str, passphrase: str | None = None) -> None:
        restore_database(self, src_path, passphrase)

    def _db_get_app(self, conn: sqlite3.Connection, app_id: str) -> FactoryAppRecord | None:
        row = conn.execute("SELECT data_json FROM apps WHERE app_id = ?", (app_id,)).fetchone()
        return self._parse_model(row[0], FactoryAppRecord, f"app {app_id}") if row else None

    def _db_put_app(self, conn: sqlite3.Connection, app: FactoryAppRecord) -> None:
        conn.execute(
            """
            INSERT INTO apps (
                app_id, slug, status, testing, sandbox_id,
                latest_request_id, dev_port, created_at, updated_at, data_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(app_id) DO UPDATE SET
                slug = excluded.slug,
                status = excluded.status,
                testing = excluded.testing,
                sandbox_id = excluded.sandbox_id,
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
