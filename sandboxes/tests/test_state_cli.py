"""Tests for `modal-sandbox state <migrate|backup|restore>` CLI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sandbox.apps import FactoryAppRecord, FactoryStateStore, LaunchRequestRecord
from sandbox.state_cli import export_modal_volume_to_dir, main


def test_export_modal_volume_to_dir_copies_nested_json_files(tmp_path):
    file_a = SimpleNamespace(path="apps/app_1.json", type=SimpleNamespace(name="FILE"))
    file_b = SimpleNamespace(path="/quotas.json", type=SimpleNamespace(name="FILE"))
    dir_entry = SimpleNamespace(path="apps", type=SimpleNamespace(name="DIRECTORY"))
    vol = MagicMock()
    vol.listdir.return_value = [dir_entry, file_a, file_b]
    vol.read_file.side_effect = [
        [b'{"app_id": "app_1"}'],
        [b'{"enabled": true}'],
    ]

    dest = tmp_path / "export"
    written = export_modal_volume_to_dir(vol, dest)
    assert written == 2
    assert (dest / "apps" / "app_1.json").read_text(encoding="utf-8") == '{"app_id": "app_1"}'
    assert (dest / "quotas.json").read_text(encoding="utf-8") == '{"enabled": true}'


def test_state_cli_migrate_backup_and_restore_roundtrip(tmp_path, capsys):
    legacy = tmp_path / "legacy"
    (legacy / "apps").mkdir(parents=True)
    (legacy / "launches").mkdir(parents=True)
    app = FactoryAppRecord(app_id="app_cli", slug="cli-app", title="CLI App", prompt="Build", testing=True)
    launch = LaunchRequestRecord(request_id="req_cli", app_id="app_cli", status="ready")
    (legacy / "apps" / "app_cli.json").write_text(app.model_dump_json(), encoding="utf-8")
    (legacy / "launches" / "req_cli.json").write_text(launch.model_dump_json(), encoding="utf-8")

    db_path = tmp_path / "data" / "factory.db"
    assert main(["migrate", "--from-dir", str(legacy), "--db-path", str(db_path)]) == 0
    assert main(["migrate", "--from-dir", str(legacy), "--db-path", str(db_path)]) == 0

    store = FactoryStateStore(db_path=db_path)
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


def test_state_cli_migrate_from_modal_volume(tmp_path):
    app = FactoryAppRecord(app_id="app_vol", slug="vol", title="Vol", prompt="Vol")
    fake_vol = MagicMock()
    fake_vol.listdir.return_value = [SimpleNamespace(path="apps/app_vol.json", type=SimpleNamespace(name="FILE"))]
    fake_vol.read_file.return_value = [app.model_dump_json().encode("utf-8")]

    db_path = tmp_path / "factory.db"
    with patch("sandbox.state_cli._open_volume", return_value=fake_vol) as open_vol:
        rc = main(["migrate", "--volume", "factory-state-v1", "--db-path", str(db_path)])
    assert rc == 0
    open_vol.assert_called_once_with("factory-state-v1", profile=None)
    assert FactoryStateStore(db_path=db_path).get_app("app_vol") is not None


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
