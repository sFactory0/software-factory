"""The one-time migration from the repository environment record store's env records into the Secrets Store (ADR 0241).

Run on the Factory Host, as an operator step, with the Secrets Store API stopped or idle:

    PYTHONPATH=sandboxes:secrets-stack/store-api python -m secrets_store_api._migrate_cli \\
        --factory-db /opt/sandbox-dashboard/.data/factory.db --organization <org> \\
        --legacy-key-file <default age key> [--legacy-key-file <Staging Key>] --dry-run

The repository environment record store holds SOPS documents, so each file is opened with the factory's SOPS helper and a legacy
key. The factory database is opened read-only: this command never writes to it (ADR 0175). A dry run decrypts
every file and reports names and conflicts without writing to the Secrets Store. Output names files, never values.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import sqlite3

from secrets_store_api import _crypto
from secrets_store_api._importer import LegacyFile, import_legacy_files
from secrets_store_api._keyring import KeyNotActive, KeyRing
from secrets_store_api._settings import Settings
from secrets_store_api._store import SecretsStore

from sandbox.factory_db import FactoryDatabase


def sops_decryptor(legacy_keys: Sequence[str]):
    """Opens a repository environment record store file with the factory's SOPS helper, trying each legacy key in turn."""
    from sandbox.env_map import is_encrypted_sops_payload
    from sandbox.env_store import decrypt_sops_payload

    def decrypt(name: str, ciphertext: bytes) -> bytes | None:
        text = ciphertext.decode("utf-8", errors="replace")
        if name == "env.map" and not is_encrypted_sops_payload(text):
            # The destination manifest is plain text by design (ADR 0182); it is kept as written. No other file
            # passes through unopened.
            return ciphertext
        for key in legacy_keys:
            try:
                return decrypt_sops_payload(text, age_private_key=key, target_filename=name).encode("utf-8")
            except Exception:  # noqa: BLE001 - the next legacy key may open it; a total failure is reported by name
                continue
        return None

    return decrypt


def read_env_files(factory_db: Path) -> list[LegacyFile]:
    """Every env/ record of the repository environment record store, read without writing to the database."""
    connection = sqlite3.connect(f"file:{factory_db}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT path, content FROM factory_project_records WHERE path LIKE 'env/%' ORDER BY path"
        ).fetchall()
    finally:
        connection.close()
    return [LegacyFile(path=row[0], ciphertext=bytes(row[1])) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate the repository environment record store's env records into the Secrets Store.")
    parser.add_argument("--factory-db", type=Path, required=True)
    parser.add_argument("--organization", required=True, help="the factory's GitHub organization (ADR 0219)")
    parser.add_argument("--legacy-key-file", type=Path, action="append", required=True,
                        help="an age identity that opened the repository environment record store files (default key, Staging Key)")
    parser.add_argument("--dry-run", action="store_true", help="decrypt and report; write nothing")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    keyring = KeyRing(settings.key_path)
    if not keyring.active and not args.dry_run:
        raise SystemExit("Activate the Secrets Store key before migrating (Secrets Dashboard > Age key).")
    legacy_keys = [path.read_text(encoding="utf-8").strip() for path in args.legacy_key_file]
    for key in legacy_keys:
        _crypto.identity_from_text(key)
    files = read_env_files(args.factory_db)
    decrypt = sops_decryptor(legacy_keys)

    if args.dry_run:
        plan = ImportPlan(files, args.organization, decrypt)
        print(f"Dry run: {len(files)} env records; {plan.openable} open with a legacy key.")
        for name in plan.unopenable:
            print(f"  cannot open: {name}")
        return 1 if plan.unopenable else 0

    store = SecretsStore(FactoryDatabase(settings.database_path))
    report = import_legacy_files(store, keyring, files, owner=args.organization, decrypt_legacy=decrypt, actor="migration")
    print(f"Imported {report.imported}; unchanged {report.unchanged}; conflicts {len(report.conflicts)}.")
    for conflict in report.conflicts:
        print(f"  conflict: {conflict}")
    return 1 if report.conflicts else 0


class ImportPlan:
    """What a dry run would do: which records open with a legacy key, and which do not."""

    def __init__(self, files: Sequence[LegacyFile], owner: str, decrypt) -> None:
        self.openable = 0
        self.unopenable: list[str] = []
        for legacy in files:
            if decrypt(legacy.path.rsplit("/", 1)[-1], legacy.ciphertext) is None:
                self.unopenable.append(legacy.path)
            else:
                self.openable += 1


if __name__ == "__main__":
    raise SystemExit(main())
