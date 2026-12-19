"""`modal-sandbox state backup` and `restore`: 0600 at creation, an encrypted form, and the plain form still works."""

import os
import stat
import sqlite3

import pytest

from sandbox import age_passphrase as age
from sandbox.apps import FactoryAppRecord, FactoryStateStore
from sandbox.apps._sqlite_io import _open_plain_snapshot, _serialize_snapshot
from sandbox.state_cli import PLAIN_BACKUP_WARNING, PASSPHRASE_ENV, main
from test_credentials_transfer.ct_support import AGE_AVAILABLE, age_decrypt

pytestmark = pytest.mark.slow_sandbox


PASSPHRASE = "correct horse battery staple"


def _seeded_store(root) -> FactoryStateStore:
    store = FactoryStateStore(db_path=root / "data" / "factory.db")
    store.save_app(FactoryAppRecord(app_id="app_1", slug="one", title="One", prompt="p"))
    return store


@pytest.fixture
def db(tmp_path):
    return _seeded_store(tmp_path)


@pytest.fixture(scope="module")
def encrypted_backup(tmp_path_factory) -> bytes:
    """One real encrypted backup of the seeded store, made once per module with PASSPHRASE from the environment.

    The bytes are immutable; each test writes them into its own directory before it restores or decrypts them.
    """
    root = tmp_path_factory.mktemp("encrypted_backup")
    store = _seeded_store(root)
    out = root / "factory.db.age"
    # Pinned here because a module-scoped fixture runs before the function-scoped autouse isolation fixture.
    with pytest.MonkeyPatch.context() as env:
        env.setenv(PASSPHRASE_ENV, PASSPHRASE)
        env.setenv("FACTORY_STATE_DB_PATH", str(store.db_path))
        assert main(["backup", "--db-path", str(store.db_path), "--output", str(out), "--encrypt"]) == 0
    assert age.looks_encrypted(out.read_bytes())
    return out.read_bytes()


def mode(path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_a_plain_backup_is_0600_and_warns_that_it_holds_credentials(db, tmp_path, capsys):
    out = tmp_path / "backups" / "factory.db"
    old = os.umask(0o000)  # a permissive umask must not widen the file
    try:
        assert main(["backup", "--db-path", str(db.db_path), "--output", str(out)]) == 0
    finally:
        os.umask(old)
    assert mode(out) == 0o600
    assert PLAIN_BACKUP_WARNING in capsys.readouterr().err
    assert out.read_bytes().startswith(b"SQLite format 3")


def test_the_backup_is_never_created_wider_than_0600(db, tmp_path, monkeypatch):
    seen = []
    real_connect = __import__("sqlite3").connect

    def spy(path, *args, **kwargs):
        if str(path).endswith(tuple(f".tmp.{os.getpid()}.{t}" for t in ())) or ".tmp." in str(path):
            seen.append(mode(path))
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr("sandbox.apps._sqlite_io.sqlite3.connect", spy)
    old = os.umask(0o000)
    try:
        db.backup_to(tmp_path / "b.db")
    finally:
        os.umask(old)
    assert seen and set(seen) == {0o600}  # already 0600 when SQLite first opens it, so no chmod-after window


def test_overwriting_a_wide_backup_leaves_a_0600_file(db, tmp_path):
    out = tmp_path / "factory.db"
    out.write_bytes(b"old")
    out.chmod(0o644)
    assert main(["backup", "--db-path", str(db.db_path), "--output", str(out)]) == 0
    assert mode(out) == 0o600


def test_an_encrypted_backup_round_trips_and_leaves_no_plaintext(db, tmp_path, capsys):
    key = tmp_path / "pass.txt"
    key.write_text(PASSPHRASE + "\n")
    out = tmp_path / "factory.db.age"
    assert main(["backup", "--db-path", str(db.db_path), "--output", str(out), "--passphrase-file", str(key)]) == 0
    assert mode(out) == 0o600 and age.looks_encrypted(out.read_bytes()) and b"SQLite format" not in out.read_bytes()
    assert PLAIN_BACKUP_WARNING not in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("factory.db")) == ["factory.db.age"]
    db.delete_app("app_1")
    assert db.get_app("app_1") is None
    assert main(["restore", "--db-path", str(db.db_path), "--input", str(out), "--passphrase-file", str(key), "--yes"]) == 0
    assert db.get_app("app_1") is not None


def test_the_passphrase_may_come_from_the_environment(db, tmp_path, monkeypatch, encrypted_backup):
    monkeypatch.setenv(PASSPHRASE_ENV, PASSPHRASE)
    out = tmp_path / "e.age"
    out.write_bytes(encrypted_backup)
    db.delete_app("app_1")
    assert main(["restore", "--db-path", str(db.db_path), "--input", str(out), "--yes"]) == 0
    assert db.get_app("app_1") is not None


def test_the_passphrase_may_be_prompted_for_twice(db, tmp_path, monkeypatch):
    # The prompt is the subject; the real encryption is covered by the round-trip tests above, so this skips its scrypt step.
    monkeypatch.setattr("sandbox.age_passphrase.encrypt", lambda data, passphrase, **kwargs: b"opaque-backup")
    answers = iter([PASSPHRASE, PASSPHRASE])
    monkeypatch.delenv(PASSPHRASE_ENV, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    assert main(["backup", "--db-path", str(db.db_path), "--output", str(tmp_path / "p.age"), "--encrypt"]) == 0
    mismatched = iter([PASSPHRASE, PASSPHRASE + "x"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(mismatched))
    with pytest.raises(SystemExit):
        main(["backup", "--db-path", str(db.db_path), "--output", str(tmp_path / "q.age"), "--encrypt"])
    assert not (tmp_path / "q.age").exists()


def test_a_short_passphrase_writes_nothing(db, tmp_path, monkeypatch):
    monkeypatch.setenv(PASSPHRASE_ENV, "short")
    out = tmp_path / "s.age"
    with pytest.raises(SystemExit):
        main(["backup", "--db-path", str(db.db_path), "--output", str(out), "--encrypt"])
    assert not out.exists()


def test_a_wrong_passphrase_restores_nothing(db, tmp_path, monkeypatch, encrypted_backup):
    out = tmp_path / "w.age"
    out.write_bytes(encrypted_backup)
    db.delete_app("app_1")
    monkeypatch.setenv(PASSPHRASE_ENV, "another passphrase here")
    with pytest.raises(SystemExit):
        main(["restore", "--db-path", str(db.db_path), "--input", str(out), "--yes"])
    assert db.get_app("app_1") is None


def test_the_plain_restore_still_works(db, tmp_path):
    out = tmp_path / "plain.db"
    main(["backup", "--db-path", str(db.db_path), "--output", str(out)])
    db.delete_app("app_1")
    assert main(["restore", "--db-path", str(db.db_path), "--input", str(out), "--yes"]) == 0
    assert db.get_app("app_1") is not None


@pytest.mark.skipif(not AGE_AVAILABLE, reason="the age command is not installed")
def test_the_encrypted_backup_opens_with_the_age_command_as_a_database(tmp_path, encrypted_backup):
    out = tmp_path / "x.age"
    out.write_bytes(encrypted_backup)
    assert age_decrypt(out, PASSPHRASE, tmp_path / "x.db") == 0
    assert (tmp_path / "x.db").read_bytes().startswith(b"SQLite format 3")


def test_the_sqlite_fallback_helpers_round_trip_without_native_serialization(tmp_path):
    source = sqlite3.connect(":memory:")
    try:
        source.execute("CREATE TABLE sample (value INTEGER)")
        source.execute("INSERT INTO sample VALUES (7)")
        source.commit()

        class _NoSerialize:
            def backup(self, target):
                source.backup(target)

        plain = _serialize_snapshot(_NoSerialize(), tmp_path / "source.db")
    finally:
        source.close()

    assert plain.startswith(b"SQLite format 3")
    restored = _open_plain_snapshot(plain)
    try:
        assert restored.execute("SELECT value FROM sample").fetchall() == [(7,)]
    finally:
        restored.close()
