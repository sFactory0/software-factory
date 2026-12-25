"""Records, revisions, names and the change log in the Secrets Store (ADR 0241)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from secrets_store_api import _crypto
from secrets_store_api._schema import InvalidName, repository_id
from secrets_store_api._store import RecordNotFound, RevisionConflict, SecretsStore

REPO = "acme/app"


def _recipient(identity) -> str:
    return _crypto.recipient_of(identity)


def _write(store: SecretsStore, identity, kind: str, name: str, text: str, *, expected, action: str = "update") -> int:
    return store.write(
        REPO,
        kind,
        name,
        text.encode("utf-8"),
        recipient=_recipient(identity),
        expected_revision=expected,
        actor="operator",
        action=action,
    )


def test_first_write_is_revision_one_and_an_update_must_name_the_revision_it_read(store, active_identity) -> None:
    assert _write(store, active_identity, "env", "default.env", "A=1\n", expected=None) == 1
    assert _write(store, active_identity, "env", "default.env", "A=2\n", expected=1) == 2

    with pytest.raises(RevisionConflict) as conflict:
        _write(store, active_identity, "env", "default.env", "A=3\n", expected=1)
    assert conflict.value.current == 2


def test_create_is_refused_when_the_record_already_exists(store, active_identity) -> None:
    _write(store, active_identity, "prompt", "review", "Be terse.", expected=None)

    with pytest.raises(RevisionConflict) as conflict:
        _write(store, active_identity, "prompt", "review", "Be kind.", expected=None)
    assert conflict.value.current == 1


def test_delete_needs_the_current_revision_and_a_missing_record_is_reported(store, active_identity) -> None:
    _write(store, active_identity, "script", "seed.sh", "echo seed\n", expected=None)

    with pytest.raises(RevisionConflict):
        store.delete(REPO, "script", "seed.sh", expected_revision=9, actor="operator")
    store.delete(REPO, "script", "seed.sh", expected_revision=1, actor="operator")

    with pytest.raises(RecordNotFound):
        store.delete(REPO, "script", "seed.sh", expected_revision=1, actor="operator")


def test_change_log_names_each_action_and_never_holds_a_value(store, active_identity) -> None:
    _write(store, active_identity, "env", "default.env", "TOKEN=very-secret-value\n", expected=None)

    entries = store.changes(10)

    assert [entry.action for entry in entries] == ["create"]
    assert entries[0].name == "default.env"
    assert all("very-secret-value" not in " ".join(str(v) for v in vars(entry).values()) for entry in entries)


def test_database_files_hold_ciphertext_and_no_private_key(store, active_identity, settings) -> None:
    marker = "PLAINTEXT-MARKER-4471"
    _write(store, active_identity, "env", "default.env", f"TOKEN={marker}\n", expected=None)
    with sqlite3.connect(settings.database_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    stored = store.get(REPO, "env", "default.env")
    assert stored is not None and stored.ciphertext.startswith(b"age-encryption.org")

    blobs = [
        Path(str(settings.database_path) + suffix).read_bytes()
        for suffix in ("", "-wal", "-shm")
        if Path(str(settings.database_path) + suffix).exists()
    ]
    for blob in blobs:
        assert marker.encode() not in blob
        assert b"AGE-SECRET-KEY" not in blob


def test_repository_listing_counts_each_kind(store, active_identity) -> None:
    _write(store, active_identity, "env", "default.env", "A=1\n", expected=None)
    _write(store, active_identity, "prompt", "review", "Be terse.", expected=None)
    _write(store, active_identity, "script", "seed.sh", "echo seed\n", expected=None)

    assert store.list_repositories() == [(REPO, {"env": 1, "prompt": 1, "script": 1})]


@pytest.mark.parametrize(
    "kind, name",
    [("secret", "x.env"), ("env", ".."), ("env", "a/b"), ("env", "bad name.env")],
)
def test_invalid_kind_or_record_name_is_refused(store, active_identity, kind: str, name: str) -> None:
    with pytest.raises(InvalidName):
        _write(store, active_identity, kind, name, "A=1\n", expected=None)


def test_repository_identity_needs_owner_and_repository() -> None:
    assert repository_id("acme", "app") == "acme/app"
    with pytest.raises(InvalidName):
        repository_id("acme", "..")
    with pytest.raises(InvalidName):
        repository_id("acme", "")
