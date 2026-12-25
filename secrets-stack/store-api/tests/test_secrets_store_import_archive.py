"""Legacy import, plain-text backup and launch bundles (ADR 0182 to ADR 0241, Q5 and Q6)."""

from __future__ import annotations

import json

from secrets_store_api import _archive, _crypto
from secrets_store_api._importer import LegacyFile, import_legacy_files
from secrets_store_api._store import SecretsStore

OWNER = "acme"
REPO = "acme/software-factory"


def _age_legacy(*identities):
    """A test decryptor: opens with whichever legacy identity seals the file."""
    def decrypt(name: str, ciphertext: bytes) -> bytes | None:
        for identity in identities:
            try:
                return _crypto.decrypt(ciphertext, identity)
            except Exception:  # noqa: BLE001 - the next legacy identity may open it
                continue
        return None

    return decrypt


def _legacy(identity, path: str, text: str) -> LegacyFile:
    return LegacyFile(path=path, ciphertext=_crypto.encrypt(text.encode("utf-8"), _crypto.recipient_of(identity)))


def test_legacy_files_import_under_their_own_key_with_kinds_from_their_names(store, keyring) -> None:
    active = _crypto.generate_identity()
    keyring.install(active)
    default_key = _crypto.generate_identity()
    staging_key = _crypto.generate_identity()
    files = [
        _legacy(default_key, "env/software-factory/default.env", "A=1\n"),
        _legacy(staging_key, "env/software-factory/staging.env", "S=2\n"),
        _legacy(default_key, "env/software-factory/env.map", "default.env=.env\n"),
        _legacy(default_key, "env/software-factory/resource_plane_ssh", "-----BEGIN KEY-----\n"),
    ]

    report = import_legacy_files(
        store,
        keyring,
        files,
        owner=OWNER,
        decrypt_legacy=_age_legacy(default_key, staging_key),
        actor="operator",
    )

    assert (report.imported, report.unchanged, report.conflicts) == (4, 0, [])
    expected = {
        ("env", "default.env"): "A=1\n",
        ("env", "staging.env"): "S=2\n",
        ("map", "env.map"): "default.env=.env\n",
        ("file", "resource_plane_ssh"): "-----BEGIN KEY-----\n",
    }
    for (kind, name), text in expected.items():
        assert _crypto.decrypt(store.get(REPO, kind, name).ciphertext, active).decode() == text


def test_rerunning_the_import_is_idempotent_and_differing_values_are_conflicts(store, keyring) -> None:
    active = _crypto.generate_identity()
    keyring.install(active)
    legacy_key = _crypto.generate_identity()
    first = [_legacy(legacy_key, "env/software-factory/default.env", "A=1\n")]
    import_legacy_files(store, keyring, first, owner=OWNER, decrypt_legacy=_age_legacy(legacy_key), actor="operator")

    again = import_legacy_files(store, keyring, first, owner=OWNER, decrypt_legacy=_age_legacy(legacy_key), actor="operator")
    changed = [_legacy(legacy_key, "env/software-factory/default.env", "A=999\n")]
    differing = import_legacy_files(
        store, keyring, changed, owner=OWNER, decrypt_legacy=_age_legacy(legacy_key), actor="operator"
    )

    assert (again.imported, again.unchanged) == (0, 1)
    assert differing.imported == 0 and len(differing.conflicts) == 1
    assert _crypto.decrypt(store.get(REPO, "env", "default.env").ciphertext, active) == b"A=1\n"


def test_a_file_no_legacy_key_opens_is_a_conflict_and_nothing_is_written(store, keyring) -> None:
    keyring.install(_crypto.generate_identity())
    stranger = _crypto.generate_identity()
    unopenable = [_legacy(stranger, "env/software-factory/default.env", "A=1\n")]

    report = import_legacy_files(
        store, keyring, unopenable, owner=OWNER, decrypt_legacy=_age_legacy(_crypto.generate_identity()), actor="operator"
    )

    assert report.imported == 0
    assert store.list_repositories() == []


def test_a_legacy_path_outside_env_is_a_conflict(store, keyring) -> None:
    keyring.install(_crypto.generate_identity())
    key = _crypto.generate_identity()

    report = import_legacy_files(
        store,
        keyring,
        [_legacy(key, "projects/software-factory/features.yml", "x: 1\n")],
        owner=OWNER,
        decrypt_legacy=_age_legacy(key),
        actor="operator",
    )

    assert report.imported == 0 and len(report.conflicts) == 1


def _seed_two_repositories(store: SecretsStore, identity) -> None:
    recipient = _crypto.recipient_of(identity)
    store.write("acme/app", "env", "default.env", b"A=1\n", recipient=recipient, expected_revision=None, actor="op")
    store.write("acme/web", "prompt", "review", b"Be terse.\n", recipient=recipient, expected_revision=None, actor="op")


def test_backup_holds_every_repository_in_clear_text_and_logs_no_values(store, keyring) -> None:
    identity = _crypto.generate_identity()
    keyring.install(identity)
    _seed_two_repositories(store, identity)

    document = json.loads(_archive.backup_document(store, keyring, actor="operator"))

    assert document["format"] == _archive.ARCHIVE_FORMAT
    assert document["repositories"]["acme/app"]["env"]["default.env"] == "A=1\n"
    assert document["repositories"]["acme/web"]["prompt"]["review"] == "Be terse.\n"
    backup_entries = [entry for entry in store.changes(10) if entry.action == "backup"]
    assert len(backup_entries) == 1
    assert "A=1" not in backup_entries[0].detail and "Be terse" not in backup_entries[0].detail


def test_launch_bundle_returns_only_the_requested_repository(store, keyring) -> None:
    identity = _crypto.generate_identity()
    keyring.install(identity)
    _seed_two_repositories(store, identity)

    bundle = _archive.launch_bundle(store, keyring, "acme/app", actor="factory-backend")

    assert bundle["repository"] == "acme/app"
    assert bundle["env"] == {"default.env": "A=1\n"}
    assert bundle["prompt"] == {}
    assert all("acme/web" not in str(value) for value in bundle.values())
