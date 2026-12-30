"""A schema registration runs its script and migration in one transaction (ADR 0202, ADR 0175; issue #835).

A crash partway through a registration leaves the database as it was, so the next start runs the whole registration
again. A fresh database still receives every store's tables.
"""

from __future__ import annotations

from contextlib import closing
import sqlite3
from pathlib import Path

import pytest

from sandbox.agent_sessions._store import AgentSessionStore
from sandbox.apps import FactoryStateStore
from sandbox.factory_db import FactoryDatabase
from sandbox.factory_records._store import FactoryRecordStore
from sandbox.github_app._connection_store import GitHubConnectionStore
from sandbox.github_app._store import GitHubLaunchStore
from sandbox.provider_snapshots._store import ProviderSnapshotStore
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from sandbox.sign_ins._service import SignIns
from sandbox.vercel._store import VercelStore

WIDGET_SCHEMA = """
CREATE TABLE IF NOT EXISTS widgets (id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS widget_audit (id INTEGER PRIMARY KEY, note TEXT NOT NULL);
"""


class SimulatedCrash(BaseException):
    """A crash that is not an Exception, so only a handler for BaseException sees it."""


def _add_label(connection: sqlite3.Connection) -> None:
    """Migrate a database from an older release: add a column, then backfill it."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(widgets)")}
    if "label" not in columns:
        connection.execute("ALTER TABLE widgets ADD COLUMN label TEXT")
        connection.execute("UPDATE widgets SET label = 'migrated'")


def _tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(path: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def _rows(path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql).fetchall()


@pytest.fixture
def crash_on(monkeypatch):
    """Route every connection through a wrapper that raises SimulatedCrash on the statement a test names."""
    open_real_connection = FactoryDatabase._open_connection
    crash = {"marker": None}

    class CrashingConnection:
        def __init__(self, connection):
            self._connection = connection

        def execute(self, sql, *params):
            if crash["marker"] and crash["marker"] in sql:
                raise SimulatedCrash(crash["marker"])
            return self._connection.execute(sql, *params)

        def __getattr__(self, name):
            return getattr(self._connection, name)

    monkeypatch.setattr(
        FactoryDatabase, "_open_connection", lambda self: CrashingConnection(open_real_connection(self))
    )
    return crash


@pytest.mark.parametrize("crash_statement", ["ADD COLUMN label", "SET label"])
def test_a_crash_partway_through_a_migration_leaves_no_partial_state(tmp_path, crash_on, crash_statement):
    path = tmp_path / "factory.db"
    database = FactoryDatabase(path)
    # The database an older release left behind: the table exists, the migrated column does not.
    with database.transaction() as connection:
        connection.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO widgets (id) VALUES (1)")

    crash_on["marker"] = crash_statement
    with pytest.raises(SimulatedCrash):
        database.register_schema("widgets", WIDGET_SCHEMA, migrate=_add_label)

    assert _tables(path) == {"widgets"}, "the script's new table must roll back with the migration"
    assert _columns(path, "widgets") == {"id"}, "the migration's ALTER must roll back"
    assert _rows(path, "SELECT id FROM widgets") == [(1,)]

    crash_on["marker"] = None
    FactoryDatabase(path).register_schema("widgets", WIDGET_SCHEMA, migrate=_add_label)

    assert {"widgets", "widget_audit"} <= _tables(path)
    assert _columns(path, "widgets") == {"id", "label"}
    assert _rows(path, "SELECT id, label FROM widgets") == [(1, "migrated")]


def test_a_fresh_database_still_registers_every_store_schema(tmp_path):
    path = tmp_path / "factory.db"
    database = FactoryDatabase(path)

    FactoryStateStore(db_path=path)
    SignIns(database)
    GitHubConnectionStore(database)
    GitHubLaunchStore(database)
    ProviderSnapshotStore(database)
    SandboxCredentialStore(database)
    VercelStore(database)
    AgentSessionStore(database)
    FactoryRecordStore(database, roots=(str(tmp_path),))

    assert _tables(path) >= {
        "apps", "launches", "singletons",  # factory_state
        "provider_accounts", "sign_ins", "sign_in_leases", "sign_in_settings",  # sign_ins
        "github_app_connection", "github_app_flows",  # github_app_connection
        "github_launch_credentials", "github_launch_tokens",  # github_app_launch
        "provider_snapshots", "sandbox_credentials", "agent_workflows", "agent_session_bootstraps", "agent_sessions",
        "vercel_connection", "vercel_sign_in", "vercel_token_refresh",  # vercel
        "factory_project_records",  # factory_records
    }
    assert "sign_in_working_copies" not in _tables(path)
    assert _rows(path, "PRAGMA journal_mode")[0][0].lower() == "wal"


def test_a_stale_working_copies_table_is_dropped_on_start(tmp_path):
    path = tmp_path / "factory.db"
    database = FactoryDatabase(path)
    with database.transaction() as connection:
        connection.execute("CREATE TABLE sign_in_working_copies (lease_token TEXT PRIMARY KEY)")
        connection.execute("INSERT INTO sign_in_working_copies (lease_token) VALUES ('stale')")
    FactoryStateStore(db_path=path)
    assert "sign_in_working_copies" not in _tables(path)
