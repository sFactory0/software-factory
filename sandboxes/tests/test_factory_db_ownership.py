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


def test_startup_retirement_deletes_scratchpad_rows_and_keeps_unrelated_state(tmp_path):
    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE "issue_drafts" (id TEXT)')
        connection.execute("INSERT INTO issue_drafts VALUES ('draft-1')")
        connection.execute(
            "INSERT INTO singletons (name, updated_at, data_json) VALUES "
            "('scratchpad_catalog', '2026-01-01T00:00:00+00:00', '{}'), "
            "('factory_settings', '2026-01-01T00:00:00+00:00', '{}')"
        )
        connection.execute(
            "CREATE TABLE factory_project_records (path TEXT PRIMARY KEY, content BLOB NOT NULL, sha TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO factory_project_records (path, content, sha, updated_at) VALUES (?, ?, ?, ?)",
            [
                ("raw/note.md", b"retired", "sha-raw", "2026-01-01"),
                ("raw/sub/deep.md", b"retired", "sha-raw-sub", "2026-01-01"),
                ("env/my-app/default.env", b"env", "sha-env", "2026-01-01"),
                ("projects/my-app/features.yml", b"kept", "sha-project", "2026-01-01"),
                ("factory-host/known_hosts", b"pin", "sha-pin", "2026-01-01"),
            ],
        )
        connection.execute(
            "CREATE TABLE provider_snapshots (dataset TEXT NOT NULL, scope TEXT NOT NULL, payload TEXT, refreshed_at TEXT, attempted_at TEXT, error TEXT, PRIMARY KEY (dataset, scope))"
        )
        connection.executemany(
            "INSERT INTO provider_snapshots (dataset, scope, payload) VALUES (?, ?, ?)",
            [
                ("github-open-issues", "acme/app|first", "{}"),
                ("github-open-issues", "acme/other|first", "{}"),
                ("vercel_usage", "team-1", "{}"),
            ],
        )

    FactoryStateStore(db_path=path)
    assert "issue_drafts" not in _tables(path)
    with sqlite3.connect(path) as connection:
        singletons = {row[0] for row in connection.execute("SELECT name FROM singletons")}
        paths = {row[0] for row in connection.execute("SELECT path FROM factory_project_records")}
        datasets = {row[0] for row in connection.execute("SELECT dataset FROM provider_snapshots")}
    assert "scratchpad_catalog" not in singletons and "factory_settings" in singletons
    assert paths == {"env/my-app/default.env", "projects/my-app/features.yml", "factory-host/known_hosts"}
    assert datasets == {"vercel_usage"}

    rows_before = (
        sorted(singletons),
        sorted(paths),
        sorted(datasets),
    )
    FactoryStateStore(db_path=path)
    FactoryStateStore(db_path=path)
    with sqlite3.connect(path) as connection:
        rows_after = (
            sorted(row[0] for row in connection.execute("SELECT name FROM singletons")),
            sorted(row[0] for row in connection.execute("SELECT path FROM factory_project_records")),
            sorted(row[0] for row in connection.execute("SELECT dataset FROM provider_snapshots")),
        )
    assert rows_after == rows_before


def test_startup_retirement_removes_drive_backup_state_and_preserves_other_state(tmp_path):
    from sandbox.host_config import _state

    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)
    store.save_app(FactoryAppRecord(app_id="app-1", slug="one", title="One", prompt="p"))

    def seed_credentials(record):
        record.entries["t3_usage_secret"] = _state.Entry(value="usage-secret")
        record.entries["test_token"] = _state.Entry(value="tok-live-0123456789abcd")

    _state.modify(store, _state.CREDENTIALS_RECORD, seed_credentials)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO singletons (name, updated_at, data_json) VALUES "
            "('drive_backup', '2026-01-01T00:00:00+00:00', '{\"client_id\":\"client-1\"}'), "
            "('factory_settings', '2026-01-01T00:00:00+00:00', '{}')"
        )
    (tmp_path / ".drive-backup.key").write_text("key")
    (tmp_path / ".drive-backup-temp").mkdir()
    (tmp_path / ".drive-backup-temp" / "archive.tar.gz.age").write_bytes(b"old")
    (tmp_path / ".drive-restore-abc").write_text("staged")
    (tmp_path / ".drive-restore-upload-xyz").write_text("upload")
    (tmp_path / ".drive-keys").write_text("keep")
    (tmp_path / "t3-usage").mkdir()
    (tmp_path / "t3-usage" / "records-1.json").write_text("{}")

    FactoryStateStore(db_path=path)

    assert not list(tmp_path.glob(".drive-backup*"))
    assert not list(tmp_path.glob(".drive-restore*"))
    assert (tmp_path / ".drive-keys").read_text() == "keep"
    assert (tmp_path / "t3-usage" / "records-1.json").read_text() == "{}"
    reopened = FactoryStateStore(db_path=path)
    with sqlite3.connect(path) as connection:
        singletons = {row[0] for row in connection.execute("SELECT name FROM singletons")}
    assert "drive_backup" not in singletons
    assert {"factory_settings", "host_credentials"} <= singletons
    with reopened._tx(read_only=True) as connection:
        credentials = reopened._db_get_singleton(connection, _state.CREDENTIALS_RECORD, _state.Record)
    assert set(credentials.entries) == {"t3_usage_secret", "test_token"}
    assert credentials.entries["t3_usage_secret"].value == "usage-secret"
    assert credentials.entries["test_token"].value == "tok-live-0123456789abcd"
    assert reopened.get_app("app-1").slug == "one"

    before = (sorted(singletons), sorted(credentials.entries), sorted(p.name for p in tmp_path.iterdir()))
    FactoryStateStore(db_path=path)
    with sqlite3.connect(path) as connection:
        singletons = {row[0] for row in connection.execute("SELECT name FROM singletons")}
    assert (sorted(singletons), sorted(p.name for p in tmp_path.iterdir())) == (before[0], before[2])


def test_startup_purges_retired_factory_test_user_host_config_rows(tmp_path):
    from sandbox.host_config import _state

    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)

    def seed_settings(record):
        record.entries["factory_test_user_enabled"] = _state.Entry(value="true")
        record.entries["factory_test_user_email"] = _state.Entry(value="tester@example.test")
        record.entries["factory_test_user_name"] = _state.Entry(value="Factory Tester")
        record.entries["tunnel_domain"] = _state.Entry(value="box.example.com")

    def seed_credentials(record):
        record.entries["factory_test_user_password"] = _state.Entry(value="correct-horse-battery")
        record.entries["test_token"] = _state.Entry(value="tok-live-0123456789abcd")

    _state.modify(store, _state.SETTINGS_RECORD, seed_settings)
    _state.modify(store, _state.CREDENTIALS_RECORD, seed_credentials)
    FactoryStateStore(db_path=path)
    reopened = FactoryStateStore(db_path=path)
    with reopened._tx(read_only=True) as connection:
        settings = reopened._db_get_singleton(connection, _state.SETTINGS_RECORD, _state.Record)
        credentials = reopened._db_get_singleton(connection, _state.CREDENTIALS_RECORD, _state.Record)
    assert set(settings.entries) == {"tunnel_domain"}
    assert set(credentials.entries) == {"test_token"}
    assert {"factory_test_user_enabled", "factory_test_user_password"} <= set(settings.seeded) | set(credentials.seeded)
    assert "correct-horse-battery" not in settings.model_dump_json() + credentials.model_dump_json()
    with sqlite3.connect(path) as connection:
        stored = "".join(row[0] for row in connection.execute("SELECT data_json FROM singletons"))
    assert "correct-horse-battery" not in stored


def test_a_fresh_database_creates_no_retired_scratchpad_storage(tmp_path):
    from sandbox.factory_records import ConfigRecordStore
    from sandbox.provider_snapshots import ProviderSnapshotStore

    path = tmp_path / "fresh.db"
    store = FactoryStateStore(db_path=path)
    ConfigRecordStore(store.database)
    ProviderSnapshotStore(store.database)

    assert "issue_drafts" not in _tables(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM singletons WHERE name = 'scratchpad_catalog'").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM factory_project_records").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM provider_snapshots").fetchone()[0] == 0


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
