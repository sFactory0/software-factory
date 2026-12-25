"""Plain-text backup archive and launch bundles (ADR 0241, Q5 and Q6).

The archive is one UTF-8 text document holding every repository's records in clear text, as the operator
chose for backup-all. The launch bundle carries one repository's records to the Factory Backend, which
injects them at launch and resume. Neither is served to a sandbox directly.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import Any

from secrets_store_api import _crypto
from secrets_store_api._keyring import KeyRing
from secrets_store_api._store import SecretsStore

ARCHIVE_FORMAT = "secrets-store-backup/1"


def _decrypt_all(store: SecretsStore, keyring: KeyRing) -> list[tuple[str, str, str, str]]:
    identity = keyring.identity
    return [
        (repository, kind, name, _crypto.decrypt(ciphertext, identity).decode("utf-8"))
        for repository, kind, name, ciphertext in store.iter_ciphertexts()
    ]


def backup_document(store: SecretsStore, keyring: KeyRing, *, actor: str) -> str:
    with keyring.lock:
        rows = _decrypt_all(store, keyring)
        store.log("backup", actor, detail=f"{len(rows)} records")
    repositories: dict[str, dict[str, dict[str, str]]] = {}
    for repository, kind, name, text in rows:
        repositories.setdefault(repository, {}).setdefault(kind, {})[name] = text
    document = {
        "format": ARCHIVE_FORMAT,
        "created_at": datetime.now(UTC).isoformat(),
        "repositories": repositories,
    }
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def launch_bundle(store: SecretsStore, keyring: KeyRing, repository: str, *, actor: str) -> dict[str, Any]:
    with keyring.lock:
        identity = keyring.identity
        bundle: dict[str, dict[str, str]] = {
            "env": {},
            "map": {},
            "file": {},
            "prompt": {},
            "script": {},
        }
        for meta in store.list_records(repository):
            stored = store.get(repository, meta.kind, meta.name)
            if stored is None:
                continue
            text = _crypto.decrypt(stored.ciphertext, identity).decode("utf-8")
            bundle[meta.kind][meta.name] = text
        store.log("bundle", actor, repository=repository, detail="launch bundle read")
    return {"repository": repository, **bundle}
