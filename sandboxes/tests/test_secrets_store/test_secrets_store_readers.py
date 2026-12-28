"""Readers and writers in store mode: the repository environment record store routes env paths to the Secrets Store (ADR 0241)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pyrage import x25519

from sandbox import secrets_store
from sandbox.secrets_store import _client as _client_module
from sandbox.factory_db import FactoryDatabase
from sandbox.environment_records._record_store import ProjectRecordStore
from sandbox.secrets_store._records import RecordError

pytestmark = pytest.mark.slow_sandbox


_RECIPIENT = str(x25519.Identity.generate().to_public())


class FakeStore:
    def __init__(self, identity_text: str = _RECIPIENT, bundle=None, records=()):
        self.identity_text = identity_text
        self.bundle_data = bundle or {}
        self.records_list = list(records)
        self.writes: list[dict] = []
        self.closed = False

    def recipient(self):
        return self.identity_text

    def records(self, repository):
        return list(self.records_list)

    def bundle(self, repository):
        return self.bundle_data

    def intake(self, repository, kind, name, ciphertext, *, expected_revision, actor):
        self.writes.append({"kind": kind, "name": name, "expected_revision": expected_revision})
        return 7

    def close(self):
        self.closed = True


@pytest.fixture
def store_on(monkeypatch) -> FakeStore:
    fake = FakeStore(bundle={"env": {"default.env": "TOKEN=from-store\n"}})
    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    monkeypatch.setattr(secrets_store, "open_client", lambda environ=None: fake)
    monkeypatch.setattr(_client_module, "open_client", lambda environ=None: fake)
    return fake


@pytest.fixture
def project_store(tmp_path: Path) -> ProjectRecordStore:
    return ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))


def test_env_reads_and_writes_go_to_the_store_and_legacy_rows_stay_in_factory_db(store_on, project_store) -> None:
    project_store.read_legacy  # the accessor exists for retirement only
    read = project_store.read("env/app/default.env")
    assert read is not None and read.content == b"TOKEN=from-store\n" and read.sha.startswith("store-revision-")

    written = project_store.write("env/app/default.env", b"TOKEN=new\n", "message")
    assert written.content == b"TOKEN=new\n"
    assert store_on.writes == [{"kind": "env", "name": "default.env", "expected_revision": None}]


def test_env_deletes_are_refused_in_store_mode(store_on, project_store) -> None:
    with pytest.raises(RecordError) as refused:
        project_store.delete("env/app/default.env", "sha", "message")
    assert refused.value.status == 409


def test_other_project_records_never_leave_factory_db(store_on, project_store) -> None:
    with pytest.raises(ValueError):
        project_store.read("projects/app/features.yml")
    with pytest.raises(ValueError):
        project_store.write("projects/app/features.yml", b"x", "message")
    assert store_on.writes == []


@pytest.mark.parametrize("path", [
    "env/app/features.yml",
    "env/app/comparison.yml",
    "env/app/vercel.yml",
    "projects/app/features.yml",
])
def test_retired_paths_never_reach_the_secrets_store(store_on, project_store, monkeypatch, path) -> None:
    from sandbox.secrets_store import _records as secrets_records

    def refuse(*args, **kwargs):
        raise AssertionError("the Secrets Store must not be called for a retired record path")

    monkeypatch.setattr(secrets_records, "stored_read", refuse)
    monkeypatch.setattr(secrets_records, "stored_write", refuse)
    monkeypatch.setattr(secrets_records, "stored_delete", refuse)
    with pytest.raises(ValueError):
        project_store.read(path)
    with pytest.raises(ValueError):
        project_store.write(path, b"x", "message")
    with pytest.raises(ValueError):
        project_store.delete(path, "sha", "message")
    with pytest.raises(ValueError):
        project_store.read_legacy(path)
    with pytest.raises(ValueError):
        project_store.delete_legacy(path, "sha", "message")
    assert store_on.writes == []


def test_the_legacy_row_is_read_and_deleted_explicitly_for_retirement(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SECRETS_STORE_ENABLED", raising=False)
    store = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    store.write("env/app/default.env", b"legacy-ciphertext", "message")
    legacy = store.read_legacy("env/app/default.env")
    assert legacy is not None and legacy.content == b"legacy-ciphertext"
    store.delete_legacy("env/app/default.env", legacy.sha, "retire")
    assert store.read_legacy("env/app/default.env") is None


def test_the_staging_reader_takes_plain_text_from_the_store_without_decrypting(store_on, monkeypatch) -> None:
    from sandbox.staging_env import read_staging_env

    class Stored:
        def __init__(self):
            self.content = b"S=1\n"
            self.sha = "store-revision-3"

    class Store:
        def read(self, path):
            return Stored()

    def refuse(_):
        raise AssertionError("the store-mode reader must not decrypt")

    result = read_staging_env(Store(), "app", decrypt=refuse)

    assert result.values == {"S": "1"} and result.sha == "store-revision-3"


def test_the_staging_writer_sends_plain_text_in_store_mode(store_on) -> None:
    from sandbox.staging_env import write_staging_env

    sent: list[tuple[str, bytes]] = []

    class Store:
        def write(self, path, content, message, *, expected_sha=None):
            sent.append((path, content))

    write_staging_env(Store(), "app", {"S": "2"}, expected_sha=None, encrypt=lambda _: pytest.fail("no encryption"))

    assert sent == [("env/app/staging.env", b"S=2\n")]


def test_the_retired_staging_key_migration_refuses_in_store_mode(store_on) -> None:
    from sandbox.host_key import _migrate_staging_key

    assert _migrate_staging_key.main([]) == 1


def test_the_launch_recipient_is_the_store_recipient_in_store_mode(store_on) -> None:
    assert secrets_store.store_recipient() == _RECIPIENT


def test_the_store_recipient_is_none_when_no_key_is_active(monkeypatch) -> None:
    from sandbox.secrets_store._client import SecretsStoreError

    class Refusing:
        def recipient(self):
            raise SecretsStoreError("no key")

        def close(self):
            pass

    monkeypatch.setattr(_client_module, "open_client", lambda environ=None: Refusing())
    assert secrets_store.store_recipient() is None
