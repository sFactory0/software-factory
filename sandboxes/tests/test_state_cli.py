"""Tests for the `modal-sandbox state` backup and restore CLI."""

from __future__ import annotations

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore
from sandbox.state_cli import main


def test_state_cli_backup_and_restore_roundtrip(tmp_path):
    db_path = tmp_path / "data" / "factory.db"
    store = FactoryStateStore(db_path=db_path)
    store.save_app(FactoryAppRecord(app_id="app_cli", slug="cli-app", title="CLI App", prompt="Build", testing=True))
    loaded = store.get_app("app_cli")
    assert loaded is not None and loaded.testing is True

    backup_path = tmp_path / "backups" / "factory.db.bak"
    assert main(["backup", "--db-path", str(db_path), "--output", str(backup_path)]) == 0
    assert backup_path.is_file()

    store.delete_app("app_cli")
    assert store.get_app("app_cli") is None

    # Restore requires --yes to prevent accidental overwrite.
    with pytest.raises(SystemExit) as exc:
        main(["restore", "--db-path", str(db_path), "--input", str(backup_path)])
    assert exc.value.code != 0

    assert main(["restore", "--db-path", str(db_path), "--input", str(backup_path), "--yes"]) == 0
    assert FactoryStateStore(db_path=db_path).get_app("app_cli") is not None


def test_state_cli_default_db_path_respects_env(tmp_path, monkeypatch):
    from sandbox.state_cli import _default_db_path

    target = tmp_path / "env-override" / "factory.db"
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(target))
    assert _default_db_path(None) == target


def test_cli_db_path_resolves_from_the_declared_data_directory_or_an_explicit_path(tmp_path, monkeypatch):
    from sandbox.apps import _sqlite

    monkeypatch.delenv("FACTORY_STATE_DB_PATH", raising=False)
    monkeypatch.delenv("FACTORY_STATE_DIR", raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "declared-data"))

    assert _sqlite.resolve_cli_db_path() == tmp_path / "declared-data" / "factory.db"
    explicit = tmp_path / "explicit.db"
    assert _sqlite.resolve_cli_db_path(str(explicit)) == explicit
