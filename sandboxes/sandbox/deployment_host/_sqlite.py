"""SQLite connection and schema helpers for the host deployment store."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
from contextlib import contextmanager


def deployment_root(root_dir: str | Path | None = None) -> Path:
    return Path(root_dir or os.environ.get("FACTORY_DEPLOYMENT_DIR", "/state"))


def database_path(root_dir: str | Path | None = None, db_path: str | Path | None = None) -> Path:
    return Path(db_path) if db_path else deployment_root(root_dir) / "deployment.sqlite3"


@contextmanager
def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    connection = sqlite3.connect(path, timeout=15, isolation_level=None)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=15000")
    try:
        yield connection
    except BaseException:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


JOBS_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
  kind TEXT NOT NULL,
  id TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  config_id TEXT,
  commit_hash TEXT,
  claimed_by TEXT,
  recovery_required INTEGER NOT NULL DEFAULT 0,
  recovery_command TEXT,
  payload TEXT NOT NULL,
  PRIMARY KEY(kind,id)
)
"""
JOBS_INDEX = "CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(kind,status,created_at)"
JOB_COLUMNS = (
    "kind,id,status,created_at,updated_at,config_id,commit_hash,claimed_by,recovery_required,recovery_command,payload"
)
WORKERS_TABLE = """
CREATE TABLE IF NOT EXISTS workers (
  kind TEXT PRIMARY KEY,
  pid TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  free_bytes INTEGER
)
"""
WORKER_COLUMNS = "kind,pid,heartbeat_at,free_bytes"
# ADR 0233: each row is one Accepted Core Factory Stack Deployment; the newest row is the rollback target.
ACCEPTED_TABLE = """
CREATE TABLE IF NOT EXISTS accepted_deployments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  deploy_id TEXT NOT NULL,
  commit_hash TEXT NOT NULL,
  config_id TEXT NOT NULL,
  schema_fingerprint TEXT NOT NULL,
  dashboard_fingerprint TEXT NOT NULL,
  components TEXT NOT NULL,
  evidence TEXT NOT NULL,
  accepted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS accepted_deployments_kind ON accepted_deployments(kind,id)
"""

SCHEMA = f"""
{JOBS_TABLE};
{JOBS_INDEX};
CREATE TABLE IF NOT EXISTS control (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admission (singleton INTEGER PRIMARY KEY CHECK(singleton=1), owner TEXT);
INSERT OR IGNORE INTO admission(singleton,owner) VALUES(1,NULL);
{WORKERS_TABLE};
{ACCEPTED_TABLE};
"""

# ADR 0212: the kinds are declared in code (DEPLOY_KINDS), not in the schema. Databases created before that carry a
# CHECK over the original three kinds, so the two tables are rebuilt once without it.
_LEGACY_KIND_CHECK = "CHECK(kind IN"


def _table_sql(db, table: str) -> str | None:
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row["sql"] if row else None


def _drop_legacy_kind_checks(db) -> None:
    """Rebuilds jobs and workers without the legacy kind CHECK, in one transaction. Idempotent."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if _LEGACY_KIND_CHECK in (_table_sql(db, "jobs") or ""):
            db.execute("DROP INDEX IF EXISTS jobs_queue")
            db.execute("ALTER TABLE jobs RENAME TO jobs_legacy")
            db.execute(JOBS_TABLE)
            db.execute(f"INSERT INTO jobs ({JOB_COLUMNS}) SELECT {JOB_COLUMNS} FROM jobs_legacy")
            db.execute("DROP TABLE jobs_legacy")
            db.execute(JOBS_INDEX)
        if _LEGACY_KIND_CHECK in (_table_sql(db, "workers") or ""):
            db.execute("ALTER TABLE workers RENAME TO workers_legacy")
            db.execute(WORKERS_TABLE)
            db.execute(f"INSERT INTO workers ({WORKER_COLUMNS}) SELECT {WORKER_COLUMNS} FROM workers_legacy")
            db.execute("DROP TABLE workers_legacy")
        db.commit()
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise


def initialize(path: Path) -> None:
    with connect(path) as db:
        db.executescript(SCHEMA)
        _drop_legacy_kind_checks(db)
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('enabled','false')")
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('submissions','false')")
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('active_config','')")
