"""Host-only migration of old staging.env ciphertext to the Staging Key."""

from __future__ import annotations

import base64

import pytest
import pyrage
from pyrage.x25519 import Identity, Recipient

from sandbox.config_store import ConfigStoreHTTPError
from sandbox.host_key import _migrate_staging_key as migration
from sandbox.staging_env import staging_env_path


VALUE = "private-migration-value-SENTINEL"


class Stored:
    def __init__(self, path: str, content: bytes, sha: str):
        self.path, self.content, self.sha = path, content, sha


class FakeStore:
    def __init__(self, files: dict[str, bytes], *, conflict: bool = False):
        self.files = {path: Stored(path, value, f"sha-{index}") for index, (path, value) in enumerate(files.items())}
        self.reads: list[str] = []
        self.writes: list[str] = []
        self.conflict = conflict

    def list_tree(self):
        return [{"path": path, "type": "blob"} for path in self.files]

    def read(self, path):
        self.reads.append(path)
        return self.files.get(path)

    def write(self, path, content, message, *, expected_sha=None):
        self.writes.append(path)
        if self.conflict:
            raise ConfigStoreHTTPError(409, {"message": "changed"}, path)
        current = self.files[path]
        assert expected_sha == current.sha
        self.files[path] = Stored(path, content, "sha-after")


@pytest.fixture
def identities(monkeypatch):
    old, staging = Identity.generate(), Identity.generate()
    monkeypatch.delenv("SANDBOX_NAME", raising=False)
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(old))
    monkeypatch.setenv("STAGING_AGE_PRIVATE_KEY", str(staging))
    return old, staging


def payload(values: str, recipient: Identity | str) -> bytes:
    public = recipient.to_public() if isinstance(recipient, Identity) else Recipient.from_str(recipient)
    encrypted = pyrage.encrypt(values.encode(), [public])
    return b"sops: fake\nENC[AES256_GCM,data:" + base64.b64encode(encrypted) + b"]\n"


def install_crypto(monkeypatch):
    from sandbox import env_store_push

    def decrypt(ciphertext, *, age_private_key, target_filename=None):
        encoded = ciphertext.split("data:", 1)[1].split("]", 1)[0]
        return pyrage.decrypt(base64.b64decode(encoded), [Identity.from_str(age_private_key)]).decode()

    def encrypt(src, dest, recipient, filename_override=None):
        dest.write_bytes(payload(src.read_text(), recipient))

    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", decrypt)
    monkeypatch.setattr(env_store_push, "run_sops_encrypt", encrypt)
    return decrypt


def make_store(old: Identity):
    return FakeStore({staging_env_path("sample-app"): payload(f"TOKEN={VALUE}\n", old)})


def test_dry_run_reports_without_writing(monkeypatch, capsys, identities):
    old, _staging = identities
    install_crypto(monkeypatch)
    store = make_store(old)

    assert migration.run_migration(store=store, old_key=str(old), staging_key=str(identities[1]), apply=False) == 0
    out, err = capsys.readouterr()
    assert "sample-app" in out and "needs migration" in out
    assert "1 needs migration" in out and VALUE not in out
    assert not err and not store.writes


def test_apply_reencrypts_to_staging_key_and_is_idempotent(monkeypatch, capsys, identities):
    old, staging = identities
    decrypt = install_crypto(monkeypatch)
    store = make_store(old)

    assert migration.run_migration(store=store, old_key=str(old), staging_key=str(staging), apply=True) == 0
    out, err = capsys.readouterr()
    ciphertext = store.files[staging_env_path("sample-app")].content.decode()
    assert "migrated" in out and VALUE not in out and not err
    assert decrypt(ciphertext, age_private_key=str(staging)) == f"TOKEN={VALUE}\n"
    with pytest.raises(Exception):
        decrypt(ciphertext, age_private_key=str(old))
    assert migration.run_migration(store=store, old_key=str(old), staging_key=str(staging), apply=True) == 0
    assert store.writes == [staging_env_path("sample-app")]


def test_neither_key_is_reported_without_exposing_error(monkeypatch, capsys, identities):
    _old, staging = identities
    install_crypto(monkeypatch)
    other = Identity.generate()
    store = make_store(other)

    assert migration.run_migration(store=store, old_key=str(Identity.generate()), staging_key=str(staging), apply=True) == 1
    out, err = capsys.readouterr()
    assert "cannot decrypt" in out and not store.writes
    assert "age" not in out.lower() and "private" not in err.lower()


def test_conditional_write_conflict_is_retryable_and_stops(monkeypatch, capsys, identities):
    old, staging = identities
    install_crypto(monkeypatch)
    store = make_store(old)
    store.conflict = True

    assert migration.run_migration(store=store, old_key=str(old), staging_key=str(staging), apply=True) == 1
    out, err = capsys.readouterr()
    assert "changed since it was read" in err and "retry" in err.lower()
    assert len(store.writes) == 1 and VALUE not in out + err


def test_refuses_inside_sandbox_before_store_access(monkeypatch, capsys, identities):
    _old, staging = identities

    class Untouched:
        def list_tree(self):
            raise AssertionError("listed inside sandbox")

    monkeypatch.setenv("SANDBOX_NAME", "sample")
    assert migration.main(["--apply"], store=Untouched(), old_key="old", staging_key=str(staging)) == 1
    _out, err = capsys.readouterr()
    assert "Factory Host" in err and "SANDBOX_NAME" not in err


def test_missing_staging_key_fails_before_store_read_or_write(monkeypatch, capsys, identities):
    old, _staging = identities
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY")
    store = make_store(old)

    assert migration.main([], store=store, old_key=str(old)) == 1
    _out, err = capsys.readouterr()
    assert "STAGING_AGE_PRIVATE_KEY" in err
    assert store.reads == [] and store.writes == []


def test_output_and_exception_messages_never_include_values_or_keys(monkeypatch, capsys, identities):
    old, staging = identities
    install_crypto(monkeypatch)
    store = make_store(old)
    store.list_tree = lambda: (_ for _ in ()).throw(RuntimeError(f"{VALUE} {old} {staging.to_public()}"))

    assert migration.run_migration(store=store, old_key=str(old), staging_key=str(staging), apply=False) == 1
    out, err = capsys.readouterr()
    assert VALUE not in out + err
    assert str(old) not in out + err and str(staging) not in out + err and str(staging.to_public()) not in out + err
    assert "RuntimeError" in err

    monkeypatch.setattr(
        "sandbox.staging_env.resolve_staging_age_key",
        lambda: (_ for _ in ()).throw(RuntimeError(f"{VALUE} {old} {staging.to_public()}")),
    )
    assert migration.main([], store=store, old_key=str(old)) == 1
    _out, err = capsys.readouterr()
    assert "RuntimeError" in err and VALUE not in err
    assert str(old) not in err and str(staging) not in err and str(staging.to_public()) not in err
