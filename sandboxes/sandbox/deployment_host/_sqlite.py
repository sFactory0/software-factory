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


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  kind TEXT NOT NULL CHECK(kind IN ('dashboard','resources','docs')),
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
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(kind,status,created_at);
CREATE TABLE IF NOT EXISTS control (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admission (singleton INTEGER PRIMARY KEY CHECK(singleton=1), owner TEXT);
INSERT OR IGNORE INTO admission(singleton,owner) VALUES(1,NULL);
CREATE TABLE IF NOT EXISTS workers (
  kind TEXT PRIMARY KEY CHECK(kind IN ('dashboard','resources','docs')),
  pid TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  free_bytes INTEGER
);
"""


def initialize(path: Path) -> None:
    with connect(path) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('enabled','false')")
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('submissions','false')")
        db.execute("INSERT OR IGNORE INTO control(key,value) VALUES('active_config','')")
