"""Activation, pending keys and age key rotation (ADR 0241, decision: re-encrypt then replace)."""

from __future__ import annotations

import pyrage
import pytest

from secrets_store_api import _crypto, _rotation
from secrets_store_api._keyring import KeyNotActive, KeyRing
from secrets_store_api._rotation import (
    PENDING_TTL_SECONDS,
    KeyAlreadyActive,
    PendingKeyError,
    BackupRequired,
    PendingKeys,
    RotationFailed,
    RotationIncomplete,
)
from secrets_store_api._store import SecretsStore

REPO = "acme/app"
RECORDS = {
    ("env", "default.env"): b"TOKEN=alpha\nREGION=eu\n",
    ("prompt", "review"): b"Review every diff for secrets.\n",
    ("script", "seed.sh"): b"#!/bin/sh\necho seed\n",
}


def _backup(store: SecretsStore) -> None:
    """Rotation needs a backup in the last 30 minutes; the real backup route logs the same row."""
    store.log("backup", "operator", detail="test backup")


def _seed(store: SecretsStore, identity) -> None:
    recipient = _crypto.recipient_of(identity)
    for (kind, name), plaintext in RECORDS.items():
        store.write(REPO, kind, name, plaintext, recipient=recipient, expected_revision=None, actor="operator")


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_activation_installs_the_first_key_only(store: SecretsStore, keyring: KeyRing) -> None:
    first = _crypto.generate_identity()

    _rotation.activate(store, keyring, first, actor="operator")

    assert keyring.active
    assert str(_crypto.read_identity(keyring.path)) == str(first)
    with pytest.raises(KeyAlreadyActive):
        _rotation.activate(store, keyring, _crypto.generate_identity(), actor="operator")


def test_activation_refuses_a_store_whose_records_no_active_key_can_open(store, keyring) -> None:
    orphan = _crypto.generate_identity()
    _seed(store, orphan)

    with pytest.raises(KeyAlreadyActive):
        _rotation.activate(store, keyring, _crypto.generate_identity(), actor="operator")
    assert not keyring.active


def test_rotation_moves_every_record_to_the_new_key_and_keeps_revisions(store, keyring) -> None:
    old = _crypto.generate_identity()
    keyring.install(old)
    _seed(store, old)
    new = _crypto.generate_identity()

    _backup(store)
    count = _rotation.rotate(store, keyring, new, actor="operator")

    assert count == len(RECORDS)
    for (kind, name), plaintext in RECORDS.items():
        stored = store.get(REPO, kind, name)
        assert _crypto.decrypt(stored.ciphertext, new) == plaintext
        assert stored.revision == 1
        with pytest.raises(pyrage.DecryptError):
            _crypto.decrypt(stored.ciphertext, old)
    assert str(_crypto.read_identity(keyring.path)) == str(new)
    assert "rotate" in [entry.action for entry in store.changes(5)]


def test_failed_rotation_leaves_every_record_and_the_key_file_unchanged(store, keyring) -> None:
    old = _crypto.generate_identity()
    keyring.install(old)
    _seed(store, old)
    with store.database.transaction() as conn:
        conn.execute("UPDATE records SET ciphertext = ? WHERE kind = 'prompt'", (b"not age ciphertext",))
    before = store.iter_ciphertexts()

    _backup(store)
    with pytest.raises(RotationFailed):
        _rotation.rotate(store, keyring, _crypto.generate_identity(), actor="operator")

    assert store.iter_ciphertexts() == before
    assert str(_crypto.read_identity(keyring.path)) == str(old)
    assert "rotate" not in [entry.action for entry in store.changes(5)]


def test_key_file_failure_after_commit_leaves_records_under_the_copied_new_key(store, keyring, monkeypatch) -> None:
    old = _crypto.generate_identity()
    keyring.install(old)
    _seed(store, old)
    new = _crypto.generate_identity()

    def disk_full(path, identity) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(_crypto, "write_identity_atomic", disk_full)
    _backup(store)
    with pytest.raises(RotationIncomplete):
        _rotation.rotate(store, keyring, new, actor="operator")

    for (kind, name), plaintext in RECORDS.items():
        assert _crypto.decrypt(store.get(REPO, kind, name).ciphertext, new) == plaintext
    assert str(keyring.identity) == str(old)


def test_rotation_without_an_active_key_is_refused(store, keyring) -> None:
    with pytest.raises(KeyNotActive):
        _rotation.rotate(store, keyring, _crypto.generate_identity(), actor="operator")


def test_pending_key_matches_only_its_own_recipient_and_expires(store, keyring) -> None:
    clock = _Clock()
    pending = PendingKeys(clock=clock)
    recipient, private_key = pending.generate()

    with pytest.raises(PendingKeyError):
        pending.matching(_crypto.recipient_of(_crypto.generate_identity()))
    assert str(pending.matching(recipient)) == private_key
    assert not keyring.active, "generating a key must not activate it"

    clock.now += PENDING_TTL_SECONDS + 1
    with pytest.raises(PendingKeyError):
        pending.matching(recipient)


def test_rotation_is_refused_without_a_backup_in_the_last_thirty_minutes(store: SecretsStore, keyring: KeyRing) -> None:
    old = _crypto.generate_identity()
    keyring.install(old)
    _seed(store, old)
    before = store.iter_ciphertexts()

    with pytest.raises(BackupRequired):
        _rotation.rotate(store, keyring, _crypto.generate_identity(), actor="operator")
    assert store.iter_ciphertexts() == before

    with store.database.transaction() as conn:
        conn.execute("INSERT INTO change_log (repository, kind, path, action, actor, at, detail) "
                     "VALUES ('', '', '', 'backup', 'operator', '2000-01-01T00:00:00+00:00', 'old')")
    with pytest.raises(BackupRequired):
        _rotation.rotate(store, keyring, _crypto.generate_identity(), actor="operator")
