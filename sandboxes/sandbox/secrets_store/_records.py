"""Env records written and read through the Secrets Store on the Factory Host (ADR 0241).

A sandbox sends an env file as plain text over its authenticated Factory channel. The Factory Backend
encrypts it to the Store's public recipient, so the Factory Backend never holds the key. A SOPS document is
refused, because the Store keeps one format and a SOPS document cannot be read back here.
"""

from __future__ import annotations

import base64
from typing import Any

import pyrage
from pyrage import x25519

from sandbox import secrets_store
from sandbox.config_store import StoredFile
from sandbox.env_store import store_repository_id
from sandbox.secrets_store import _bundle
from sandbox.secrets_store._client import SecretsStoreClient, SecretsStoreError

_SOPS_MARKERS = (b"ENC[AES256_GCM", b'"sops":', b"\nsops_", b"\nsops:")


class RecordError(Exception):
    """A record request the Store refuses. ``status`` is the HTTP status the Factory API answers with."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def is_env_record_path(path: str) -> bool:
    """`env/<repo>/<file>` is held by the Secrets Store once it is enabled (ADR 0241)."""
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == "env" and bool(parts[1]) and bool(parts[2])


def _split(path: str) -> tuple[str, str]:
    _, repo_name, name = path.split("/")
    return store_repository_id(repo_name), name


def stored_read(path: str) -> StoredFile | None:
    repository, name = _split(path)
    found = read_env_record(repository, name)
    if found is None:
        return None
    return StoredFile(path=path, content=base64.b64decode(found["content"]), sha=found["sha"])


def stored_write(path: str, content: bytes) -> StoredFile:
    repository, name = _split(path)
    result = write_env_record(repository, name, content, actor="factory-route")
    return StoredFile(path=path, content=content, sha=result["sha"])


def stored_delete(path: str) -> None:
    del path
    raise RecordError(409, "Env files are removed in the Secrets Dashboard.")


def is_sops_document(content: bytes) -> bool:
    return any(marker in content for marker in _SOPS_MARKERS)


def _client() -> SecretsStoreClient:
    return secrets_store.open_client()


def write_env_record(repository: str, name: str, content: bytes, *, actor: str) -> dict[str, Any]:
    if is_sops_document(content):
        raise RecordError(422, "The Secrets Store takes plain text. Upgrade push-repo-env and push again.")
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise RecordError(422, "The env file must be UTF-8 text.") from None
    kind = _bundle.kind_for_name(name)
    client = _client()
    try:
        recipient = client.recipient()
        if not recipient:
            raise RecordError(503, "The Secrets Store has no active key yet.")
        current = {(entry["kind"], entry["name"]): entry["revision"] for entry in client.records(repository)}
        ciphertext = pyrage.encrypt(text.encode("utf-8"), [x25519.Recipient.from_str(recipient)])
        revision = client.intake(
            repository,
            kind,
            name,
            ciphertext,
            expected_revision=current.get((kind, name)),
            actor=actor,
        )
    except SecretsStoreError as exc:
        if exc.status == 409:
            raise RecordError(409, "The record changed while it was written. Pull it, then push again.") from None
        raise RecordError(502, str(exc)) from None
    finally:
        client.close()
    return {"path": f"env/{repository.split('/', 1)[1]}/{name}", "sha": f"store-revision-{revision}", "size": len(content)}


def read_env_record(repository: str, name: str) -> dict[str, Any] | None:
    client = _client()
    try:
        bundle = client.bundle(repository)
        revisions = {(entry["kind"], entry["name"]): entry["revision"] for entry in client.records(repository)}
    except SecretsStoreError as exc:
        raise RecordError(502, str(exc)) from None
    finally:
        client.close()
    kind = _bundle.kind_for_name(name)
    text = (bundle.get(kind) or {}).get(name)
    if text is None:
        return None
    revision = revisions.get((kind, name))
    return {
        "path": f"env/{repository.split('/', 1)[1]}/{name}",
        "sha": f"store-revision-{revision}",
        "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


def retire_env_records(repository: str, paths: list[str], *, store_read, store_delete) -> dict[str, Any]:
    """Deletes one repository's env rows only when the Secrets Store holds a record for each one (ADR 0241).

    Every path must belong to the selected repository under ``env/<repository>/``. A row with no Secrets
    Store record is named and nothing is deleted, so a partial migration cannot lose data.
    """
    clean = repository.strip()
    if not clean or "/" in clean or "\\" in clean or clean in (".", ".."):
        raise RecordError(400, "A single repository name is required.")
    names: dict[str, str] = {}
    for path in paths:
        parts = path.split("/")
        if len(parts) != 3 or parts[0] != "env" or parts[1] != clean or not parts[2]:
            raise RecordError(400, f"{path} is not an env record of repository {clean}.")
        names[path] = parts[2]
    if not paths:
        return {"retired": 0}
    client = _client()
    try:
        store_repository = store_repository_id(clean)
        try:
            recorded = {
                (entry["kind"], entry["name"]) for entry in client.records(store_repository)
            }
        except SecretsStoreError as exc:
            raise RecordError(502, str(exc)) from None
    finally:
        client.close()
    missing = [
        path
        for path in paths
        if (_bundle.kind_for_name(names[path]), names[path]) not in recorded
    ]
    if missing:
        raise RecordError(409, "No Secrets Store record for: " + ", ".join(missing) + ". Nothing was deleted.")
    for path in paths:
        stored = store_read(path)
        if stored is not None:
            store_delete(path, stored.sha, "Retire env record after migration to the Secrets Store (ADR 0241)")
    return {"retired": len(paths)}
