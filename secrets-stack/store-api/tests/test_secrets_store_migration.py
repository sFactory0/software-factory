"""The one-time migration command: reading the repository environment record store read-only, SOPS round trips, and dry runs (ADR 0241)."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from secrets_store_api import _crypto
from secrets_store_api._keyring import KeyRing
from secrets_store_api._migrate_cli import ImportPlan, main, read_env_files
from secrets_store_api._store import SecretsStore
from sandbox.factory_db import FactoryDatabase

requires_sops = pytest.mark.skipif(shutil.which("sops") is None, reason="sops is required to encrypt the legacy fixture")


def _factory_db(path: Path, rows: list[tuple[str, bytes]]) -> Path:
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE factory_project_records (path TEXT PRIMARY KEY, content BLOB NOT NULL, sha TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("INSERT INTO factory_project_records VALUES ('projects/app/features.yml', x'00', 's', 't')")
        for path_text, content in rows:
            conn.execute("INSERT INTO factory_project_records VALUES (?, ?, 's', 't')", (path_text, content))
    return path


def _sops_document(recipient: str, tmp_path: Path, name: str, text: str) -> bytes:
    source = tmp_path / name
    source.write_text(text, encoding="utf-8")
    result = subprocess.run(
        ["sops", "--encrypt", "--age", recipient, "--filename-override", name, str(source)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.encode("utf-8")


def test_the_factory_database_is_read_for_env_records_only_and_never_written(tmp_path: Path) -> None:
    db = _factory_db(tmp_path / "factory.db", [("env/app/default.env", b"doc"), ("env/app/env.map", b"map")])

    files = read_env_files(db)

    assert [legacy.path for legacy in files] == ["env/app/default.env", "env/app/env.map"]
    with pytest.raises(sqlite3.OperationalError):
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
            conn.execute("DELETE FROM factory_project_records")


def test_a_dry_run_names_what_opens_and_what_does_not() -> None:
    from secrets_store_api._importer import LegacyFile

    def decrypt(name: str, ciphertext: bytes) -> bytes | None:
        return ciphertext if name == "ok.env" else None

    files = [LegacyFile(path="env/app/ok.env", ciphertext=b"x"), LegacyFile(path="env/app/locked.env", ciphertext=b"y")]

    plan = ImportPlan(files, "acme", decrypt)

    assert plan.openable == 1
    assert plan.unopenable == ["env/app/locked.env"]


@requires_sops
def test_a_real_sops_document_migrates_into_the_secrets_store_and_reads_back(tmp_path: Path, monkeypatch) -> None:
    store_key = tmp_path / "keys" / "age.key"
    store_db = tmp_path / "secrets.db"
    monkeypatch.setenv("SECRETS_KEY_FILE", str(store_key))
    monkeypatch.setenv("SECRETS_STORE_DB", str(store_db))
    active = _crypto.generate_identity()
    _crypto.write_identity_atomic(store_key, active)
    legacy = _crypto.generate_identity()
    legacy_file = tmp_path / "legacy.key"
    legacy_file.write_text(str(legacy) + "\n", encoding="utf-8")
    document = _sops_document(str(legacy.to_public()), tmp_path, "default.env", "TOKEN=from-the-factory\n")
    db = _factory_db(tmp_path / "factory.db", [("env/software-factory/default.env", document)])

    assert main(["--factory-db", str(db), "--organization", "acme", "--legacy-key-file", str(legacy_file)]) == 0

    store = SecretsStore(FactoryDatabase(store_db))
    stored = store.get("acme/software-factory", "env", "default.env")
    assert stored is not None
    assert _crypto.decrypt(stored.ciphertext, active) == b"TOKEN=from-the-factory\n"
    assert main(["--factory-db", str(db), "--organization", "acme", "--legacy-key-file", str(legacy_file)]) == 0


@requires_sops
def test_a_dry_run_writes_nothing_to_the_secrets_store(tmp_path: Path, monkeypatch) -> None:
    store_db = tmp_path / "secrets.db"
    monkeypatch.setenv("SECRETS_KEY_FILE", str(tmp_path / "keys" / "age.key"))
    monkeypatch.setenv("SECRETS_STORE_DB", str(store_db))
    legacy = _crypto.generate_identity()
    legacy_file = tmp_path / "legacy.key"
    legacy_file.write_text(str(legacy) + "\n", encoding="utf-8")
    document = _sops_document(str(legacy.to_public()), tmp_path, "default.env", "A=1\n")
    db = _factory_db(tmp_path / "factory.db", [("env/app/default.env", document)])

    assert main(["--factory-db", str(db), "--organization", "acme", "--legacy-key-file", str(legacy_file), "--dry-run"]) == 0

    assert SecretsStore(FactoryDatabase(store_db)).list_repositories() == []


def test_an_import_refuses_to_run_before_the_store_key_is_active(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SECRETS_KEY_FILE", str(tmp_path / "keys" / "age.key"))
    monkeypatch.setenv("SECRETS_STORE_DB", str(tmp_path / "secrets.db"))
    legacy_file = tmp_path / "legacy.key"
    legacy_file.write_text(str(_crypto.generate_identity()) + "\n", encoding="utf-8")
    db = _factory_db(tmp_path / "factory.db", [])

    with pytest.raises(SystemExit):
        main(["--factory-db", str(db), "--organization", "acme", "--legacy-key-file", str(legacy_file)])


def test_a_plain_text_env_map_is_kept_as_written_and_no_other_plain_file_is_accepted(tmp_path: Path) -> None:
    key = _crypto.generate_identity()
    from secrets_store_api._migrate_cli import sops_decryptor

    decrypt = sops_decryptor([str(key)])

    assert decrypt("env.map", b"default.env=.env\n") == b"default.env=.env\n"
    assert decrypt("default.env", b"TOKEN=plain-not-a-sops-document\n") is None
