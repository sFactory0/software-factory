"""Env records written and read through the Secrets Store on the Factory Host (ADR 0241)."""

from __future__ import annotations

import base64
from pathlib import Path

import pyrage
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pyrage import x25519

from sandbox import secrets_store
from sandbox.env_store_push import _transport
from sandbox.environment_records._record_routes import router
from sandbox.secrets_store import _records
from sandbox.secrets_store._client import SecretsStoreError

pytestmark = pytest.mark.slow_sandbox

REPO = "acme/app"


class FakeStore:
    def __init__(self, identity=None, records=(), bundle=None, conflict=False):
        self.identity = identity
        self.records_list = list(records)
        self.bundle_data = bundle or {}
        self.conflict = conflict
        self.intakes: list[dict] = []
        self.closed = False

    def recipient(self):
        return str(self.identity.to_public()) if self.identity else None

    def records(self, repository):
        return list(self.records_list)

    def bundle(self, repository):
        return self.bundle_data

    def intake(self, repository, kind, name, ciphertext, *, expected_revision, actor):
        if self.conflict:
            raise SecretsStoreError("The record changed since it was read.", 409, 4)
        self.intakes.append(
            {"repository": repository, "kind": kind, "name": name, "ciphertext": ciphertext,
             "expected_revision": expected_revision, "actor": actor}
        )
        return 2

    def close(self):
        self.closed = True


@pytest.fixture
def identity() -> x25519.Identity:
    return x25519.Identity.generate()


def _use(monkeypatch: pytest.MonkeyPatch, fake: FakeStore) -> FakeStore:
    monkeypatch.setattr(secrets_store, "open_client", lambda environ=None: fake)
    return fake


def test_plain_text_is_encrypted_to_the_store_recipient_at_the_current_revision(monkeypatch, identity) -> None:
    fake = _use(monkeypatch, FakeStore(identity=identity, records=[{"kind": "env", "name": "default.env", "revision": 3}]))

    result = _records.write_env_record(REPO, "default.env", b"TOKEN=plain\n", actor="factory-route")

    [intake] = fake.intakes
    assert intake["expected_revision"] == 3
    assert intake["kind"] == "env" and intake["name"] == "default.env"
    assert pyrage.decrypt(intake["ciphertext"], [identity]) == b"TOKEN=plain\n"
    assert result == {"path": "env/app/default.env", "sha": "store-revision-2", "size": len(b"TOKEN=plain\n")}
    assert fake.closed


def test_a_sops_document_is_refused_before_anything_is_stored(monkeypatch, identity) -> None:
    fake = _use(monkeypatch, FakeStore(identity=identity))
    sops_document = b"TOKEN=ENC[AES256_GCM,data:abc,iv:def]\nsops_mac=x\n"

    with pytest.raises(_records.RecordError) as refused:
        _records.write_env_record(REPO, "default.env", sops_document, actor="factory-route")

    assert refused.value.status == 422 and not fake.intakes


def test_a_file_that_is_not_utf8_is_refused(monkeypatch, identity) -> None:
    _use(monkeypatch, FakeStore(identity=identity))
    with pytest.raises(_records.RecordError) as refused:
        _records.write_env_record(REPO, "default.env", b"\xff\xfe", actor="factory-route")
    assert refused.value.status == 422


def test_writing_before_a_key_is_active_is_unavailable(monkeypatch) -> None:
    _use(monkeypatch, FakeStore(identity=None))
    with pytest.raises(_records.RecordError) as unavailable:
        _records.write_env_record(REPO, "default.env", b"A=1\n", actor="factory-route")
    assert unavailable.value.status == 503


def test_a_stale_write_is_reported_as_a_conflict(monkeypatch, identity) -> None:
    _use(monkeypatch, FakeStore(identity=identity, conflict=True))
    with pytest.raises(_records.RecordError) as conflict:
        _records.write_env_record(REPO, "default.env", b"A=1\n", actor="factory-route")
    assert conflict.value.status == 409


def test_reads_return_the_plain_text_from_the_bundle_and_none_when_absent(monkeypatch, identity) -> None:
    _use(monkeypatch, FakeStore(identity=identity, records=[{"kind": "env", "name": "default.env", "revision": 5}],
                                bundle={"env": {"default.env": "A=1\n"}}))

    found = _records.read_env_record(REPO, "default.env")
    missing = _records.read_env_record(REPO, "web.env")

    assert found == {"path": "env/app/default.env", "sha": "store-revision-5",
                     "content": base64.b64encode(b"A=1\n").decode("ascii")}
    assert missing is None


@pytest.fixture
def record_client(monkeypatch, identity) -> TestClient:
    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")
    _use(monkeypatch, FakeStore(identity=identity, bundle={"env": {"default.env": "A=1\n"}}))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_the_record_routes_send_env_writes_to_the_store_and_refuse_env_deletes(record_client) -> None:
    content = base64.b64encode(b"A=1\n").decode("ascii")

    written = record_client.put("/api/project-records/env/app/default.env", json={"content": content})
    read = record_client.get("/api/project-records/env/app/default.env")
    deleted = record_client.request("DELETE", "/api/project-records/env/app/default.env", json={"expected_sha": "x"})

    assert written.status_code == 200 and written.json()["sha"].startswith("store-revision-")
    assert base64.b64decode(read.json()["content"]) == b"A=1\n"
    assert deleted.status_code == 409


def test_the_cli_sends_plain_text_only_in_store_writes_mode(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / ".env"
    source.write_text("TOKEN=cli-plain\n", encoding="utf-8")
    sent: list[bytes] = []

    def commit(**kwargs):
        sent.append(kwargs["content_bytes"])
        return "sha"

    monkeypatch.setenv("SECRETS_STORE_WRITES", "1")
    _transport._encrypt_and_commit(source, "acme", "vault", "env/app/default.env", "t", "age1x", commit_fn=commit)

    assert sent == [b"TOKEN=cli-plain\n"]


def test_a_sandbox_gets_the_plain_text_write_flag_only_when_the_store_is_enabled(monkeypatch) -> None:
    from sandbox import env_store

    monkeypatch.delenv("SECRETS_STORE_ENABLED", raising=False)
    assert env_store.sandbox_env_flags() == {}
    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")
    assert env_store.sandbox_env_flags() == {"SECRETS_STORE_WRITES": "1"}


def test_retiring_deletes_a_row_only_when_the_store_holds_it(monkeypatch) -> None:
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    _use(monkeypatch, FakeStore(identity=None, records=[{"kind": "env", "name": "default.env", "revision": 1}]))
    deleted: list[tuple[str, str]] = []

    result = _records.retire_env_records(
        "app",
        ["env/app/default.env"],
        store_read=lambda path: type("Stored", (), {"sha": "abc"})(),
        store_delete=lambda path, sha, message: deleted.append((path, sha)),
    )

    assert result == {"retired": 1}
    assert deleted == [("env/app/default.env", "abc")]


def test_retiring_refuses_everything_when_one_row_has_no_store_record(monkeypatch) -> None:
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    _use(monkeypatch, FakeStore(identity=None, records=[{"kind": "env", "name": "default.env", "revision": 1}]))
    deleted: list[tuple[str, str]] = []

    with pytest.raises(_records.RecordError) as refused:
        _records.retire_env_records(
            "app",
            ["env/app/default.env", "env/app/web.env"],
            store_read=lambda path: type("Stored", (), {"sha": "abc"})(),
            store_delete=lambda path, sha, message: deleted.append((path, sha)),
        )

    assert refused.value.status == 409
    assert "env/app/web.env" in refused.value.detail
    assert deleted == []


def test_retiring_validates_one_repository_and_rejects_other_paths_before_storing(monkeypatch) -> None:
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    fake = _use(monkeypatch, FakeStore(identity=None, records=[{"kind": "env", "name": "default.env", "revision": 1}]))
    deleted: list[tuple[str, str]] = []

    with pytest.raises(_records.RecordError) as refused:
        _records.retire_env_records(
            "app",
            ["env/app/default.env", "env/other/default.env"],
            store_read=lambda path: type("Stored", (), {"sha": "abc"})(),
            store_delete=lambda path, sha, message: deleted.append((path, sha)),
        )

    assert refused.value.status == 400
    assert "env/other/default.env" in refused.value.detail
    assert deleted == []
    assert fake.closed is False

    with pytest.raises(_records.RecordError) as invalid:
        _records.retire_env_records(
            "acme/app",
            ["env/app/default.env"],
            store_read=lambda path: None,
            store_delete=lambda path, sha, message: None,
        )
    assert invalid.value.status == 400
