"""Characterization of the stores that share factory.db: schema, retention, privacy, and transactions."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import stat

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore
from sandbox.apps._retirement import RETIRED_STATE_PATHS, RETIRED_TABLES
from sandbox.factory_db import FactoryDatabase
from sandbox.sign_ins import SignIns


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_every_store_reads_the_same_wal_database_and_tables(tmp_path):
    path = tmp_path / "factory.db"
    factory = FactoryStateStore(db_path=path)
    signins = SignIns(str(path))
    factory.save_app(FactoryAppRecord(app_id="app-1", slug="one", title="One", prompt="p"))
    signin = signins.create_account("codex", "main")["sign_ins"][0]

    assert _tables(path) >= {
        "apps", "launches", "singletons", "provider_accounts", "sign_ins", "sign_in_leases",
    }
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    reopened = FactoryStateStore(db_path=path)
    assert reopened.get_app("app-1").slug == "one"
    assert SignIns(str(path)).sign_in(signin["id"])["name"] == "Sign-in 1"


def test_startup_retires_removed_feature_tables_and_host_state(tmp_path):
    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)
    store.save_app(FactoryAppRecord(app_id="app-1", slug="one", title="One", prompt="p"))
    with sqlite3.connect(path) as connection:
        for table in RETIRED_TABLES:
            connection.execute(f'CREATE TABLE "{table}" (id TEXT)')
    (tmp_path / "automations" / "runs").mkdir(parents=True)
    (tmp_path / "automations" / "runs" / "workspace.txt").write_text("retired")
    (tmp_path / "testing-reports").mkdir()
    (tmp_path / "testing-reports" / "report.json").write_text("{}")
    (tmp_path / "testing-state").mkdir()
    (tmp_path / "automation-worker.heartbeat").write_text("beat")
    (tmp_path / "automation-worker.lock").write_text("lock")

    FactoryStateStore(db_path=path)

    assert not set(RETIRED_TABLES) & _tables(path)
    assert "decisions" in RETIRED_TABLES
    assert {"apps", "launches", "singletons"} <= _tables(path)
    assert all(not (tmp_path / name).exists() for name in RETIRED_STATE_PATHS)
    assert FactoryStateStore(db_path=path).get_app("app-1").slug == "one"


def test_every_store_keeps_the_database_file_private(tmp_path):
    path = tmp_path / "factory.db"
    path.write_bytes(b"")
    path.chmod(0o644)
    FactoryStateStore(db_path=path)
    SignIns(str(path))
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        if target.exists():
            assert _mode(target) == 0o600, target


def test_factory_database_owns_wal_timeout_privacy_and_reentrant_transactions(tmp_path):
    path = tmp_path / "factory.db"
    path.write_bytes(b"")
    path.chmod(0o644)
    database = FactoryDatabase(path, busy_timeout_ms=4321)
    migrations = []

    database.register_schema(
        "probe", "CREATE TABLE IF NOT EXISTS probe(id INTEGER)", migrate=migrations.append
    )
    database.register_schema("probe", "CREATE TABLE IF NOT EXISTS probe(id INTEGER)")

    with database.transaction() as connection:
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 4321
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        with database.read() as nested:
            assert nested is connection
            nested.execute("INSERT INTO probe VALUES (1)")

    with database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 1
        with pytest.raises(RuntimeError, match="read-only"):
            with database.transaction():
                pass

    assert len(migrations) == 1
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        if target.exists():
            assert _mode(target) == 0o600
