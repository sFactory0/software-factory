"""One-time import of repository environment record store environment files into the Secrets Store (ADR 0182 -> ADR 0241).

Legacy paths are `env/<repo>/<file>` in factory.db. Their repository names are bare, so every file is
placed under the factory's one GitHub organization (ADR 0219). A file is decrypted with whichever legacy
identity opens it (the default key or the Staging Key), then stored under the active key. Re-running the
import is idempotent: identical files are counted as unchanged, and a differing record is a conflict that
is never overwritten.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from secrets_store_api import _crypto
from secrets_store_api._keyring import KeyRing
from secrets_store_api._schema import InvalidName, record_name, repository_id
from secrets_store_api._store import SecretsStore


@dataclass(frozen=True)
class LegacyFile:
    path: str
    ciphertext: bytes


@dataclass
class ImportReport:
    imported: int = 0
    unchanged: int = 0
    conflicts: list[str] = field(default_factory=list)


def kind_for_legacy_name(name: str) -> str:
    if name == "env.map":
        return "map"
    if name.endswith(".env"):
        return "env"
    return "file"


def name_of(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def legacy_target(path: str, owner: str) -> tuple[str, str, str]:
    """Map `env/<repo>/<file>` to (repository id, kind, record name)."""
    parts = path.split("/")
    if len(parts) != 3 or parts[0] != "env":
        raise InvalidName(f"{path} is not an env/<repo>/<file> path.")
    repository = repository_id(owner, parts[1])
    name = record_name(parts[2])
    return repository, kind_for_legacy_name(name), name


# A legacy decryptor opens one repository environment record store file: it receives the file's name and its stored bytes, and
# returns the plain text, or None when no legacy key opens it. The factory stores SOPS documents, so the
# command-line migration supplies a SOPS-backed decryptor; tests supply an age-backed one.
LegacyDecrypt = Callable[[str, bytes], bytes | None]


def import_legacy_files(
    store: SecretsStore,
    keyring: KeyRing,
    files: Iterable[LegacyFile],
    *,
    owner: str,
    decrypt_legacy: LegacyDecrypt,
    actor: str,
) -> ImportReport:
    report = ImportReport()
    recipient = keyring.recipient
    for legacy in files:
        try:
            repository, kind, name = legacy_target(legacy.path, owner)
        except InvalidName as exc:
            report.conflicts.append(str(exc))
            continue
        plaintext = decrypt_legacy(name_of(legacy.path), legacy.ciphertext)
        if plaintext is None:
            report.conflicts.append(f"{legacy.path} does not decrypt with a legacy key; nothing written.")
            continue
        with keyring.lock:
            existing = store.get(repository, kind, name)
            if existing is not None:
                current = _crypto.decrypt(existing.ciphertext, keyring.identity)
                if current == plaintext:
                    report.unchanged += 1
                else:
                    report.conflicts.append(f"{repository} {kind} {name} already holds a different value.")
                continue
            store.write(
                repository,
                kind,
                name,
                plaintext,
                recipient=recipient,
                expected_revision=None,
                actor=actor,
                action="import",
            )
        report.imported += 1
    return report
