"""CLI for migrating legacy Modal Volume state into SQLite and running online hot backups."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Sequence

import modal

from sandbox.apps._sqlite import resolve_cli_db_path
from sandbox.age_passphrase import NotDecryptable, looks_encrypted
from sandbox.apps._sqlite_io import is_encrypted_backup
from sandbox.apps._store import FactoryStateStore
from sandbox.factory_reservations import scope_for_factory_db
from sandbox.factory_reservations._remote import run_reserved
from sandbox.profiles import get_client_for_profile
from sandbox.t3_usage import T3UsageStore

LEGACY_STATE_VOLUME_NAME = "factory-state-v1"
PASSPHRASE_ENV = "FACTORY_BACKUP_PASSPHRASE"
PLAIN_BACKUP_WARNING = (
    "Warning: this backup is not encrypted. It contains every credential in the Factory Backend store (Modal tokens, the "
    "GitHub token, Sign-ins, Builder Workspace passwords). Keep it private, or write it with --encrypt."
)


def _open_volume(volume_name: str, *, profile: str | None = None) -> modal.Volume:
    client = get_client_for_profile(profile) if profile else None
    kwargs: dict[str, Any] = {"create_if_missing": False}
    if client is not None:
        kwargs["client"] = client
    return modal.Volume.from_name(volume_name, **kwargs)


def export_modal_volume_to_dir(volume: Any, dest_dir: Path | str) -> int:
    """Downloads all regular files from a Modal Volume into dest_dir safely."""
    root = Path(dest_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    written = 0
    for entry in volume.listdir("/", recursive=True):
        entry_type = getattr(getattr(entry, "type", None), "name", None) or str(getattr(entry, "type", ""))
        if "DIRECTORY" in entry_type.upper():
            continue
        rel = str(getattr(entry, "path", "")).lstrip("/")
        if not rel or ".." in Path(rel).parts:
            continue
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Unsafe volume entry path: {rel!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"".join(volume.read_file(entry.path))
        target.write_bytes(payload)
        written += 1
    return written


def _default_db_path(explicit: str | None) -> Path:
    return resolve_cli_db_path(explicit)


def _passphrase(args: argparse.Namespace, *, confirm: bool) -> str:
    """The passphrase from ``--passphrase-file``, else ``$FACTORY_BACKUP_PASSPHRASE``, else a hidden prompt.

    It is never taken from the command line itself, where any user on the machine could read it in the process list.
    """
    if args.passphrase_file:
        text = Path(args.passphrase_file).read_text(encoding="utf-8")
        return text[:-1] if text.endswith("\n") else text
    if os.environ.get(PASSPHRASE_ENV):
        return os.environ[PASSPHRASE_ENV]
    entered = getpass.getpass("Backup passphrase: ")
    if confirm and getpass.getpass("Repeat the passphrase: ") != entered:
        raise ValueError("The passphrases do not match.")
    return entered


def _passphrase_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--passphrase-file", default=None,
        help=f"File holding the passphrase. Without it the passphrase comes from ${PASSPHRASE_ENV}, else a hidden prompt.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox state",
        description="Migrate Factory Backend JSON state into SQLite and run online hot backups.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    mig = sub.add_parser("migrate", help="Idempotently import factory-state-v1 JSON files into factory.db.")
    mig.add_argument("--from-dir", default=None, help="Import directly from an exported local JSON directory.")
    mig.add_argument(
        "--volume",
        default=LEGACY_STATE_VOLUME_NAME,
        help=f"Source Modal Volume name when --from-dir is omitted (default: {LEGACY_STATE_VOLUME_NAME}).",
    )
    mig.add_argument("--profile", default=None, help="Modal profile owning the source Volume.")
    mig.add_argument("--db-path", default=None, help="Target SQLite factory.db path.")

    dec = sub.add_parser(
        "import-decisions",
        help="One-time, idempotent import of Central Config Store decisions/*.yml into factory.db.",
    )
    dec.add_argument("--org", default=None, help="GitHub organization holding the Central Config Store (GH_ORG_NAME).")
    dec.add_argument("--token", default=None, help="GitHub token (GH_TOKEN).")
    dec.add_argument("--db-path", default=None, help="Target SQLite factory.db path.")

    bak = sub.add_parser("backup", help="Write an online integrity-checked SQLite hot backup.")
    bak.add_argument("--db-path", default=None, help="Source SQLite factory.db path.")
    bak.add_argument("--output", required=True, help="Destination backup file path (written with mode 0600).")
    bak.add_argument(
        "--encrypt", action="store_true",
        help="Encrypt the backup with a passphrase, in the age format (also opened by the standard `age -d`). "
             "Implied by --passphrase-file.",
    )
    bak.add_argument(
        "--no-t3-usage", action="store_true",
        help="Skip writing the companion T3 usage archive when t3-usage/ exists beside factory.db.",
    )
    _passphrase_options(bak)

    rst = sub.add_parser("restore", help="Verify and restore a SQLite backup into factory.db.")
    rst.add_argument("--db-path", default=None, help="Destination SQLite factory.db path.")
    rst.add_argument("--input", required=True, help="Backup file to restore: a plain SQLite backup or an encrypted one.")
    rst.add_argument(
        "--t3-usage-archive", default=None,
        help="Optional companion T3 usage tarball archive to restore beside factory.db.",
    )
    rst.add_argument(
        "--no-t3-usage", action="store_true",
        help="Skip restoring any companion T3 usage archive.",
    )
    _passphrase_options(rst)
    rst.add_argument("--yes", action="store_true", help="Confirm overwriting destination factory.db.")

    return parser


def _import_decisions(store: FactoryStateStore, args: argparse.Namespace) -> int:
    """Move legacy `decisions/<id>.yml` records into the one live Factory State Store."""
    from sandbox.config_store import CentralConfigStore, ConfigStoreError
    from sandbox.decisions import DecisionError, DecisionStore, parse_decision
    from sandbox.env_store import resolve_gh_org, resolve_gh_token

    owner = args.org or resolve_gh_org()
    token = args.token or resolve_gh_token()
    if not owner or not token:
        print("Error: GH_ORG_NAME and GH_TOKEN are required to read the Central Config Store.", file=sys.stderr)
        return 1
    config = CentralConfigStore(owner, token)
    decisions = DecisionStore(store.database)
    imported = skipped = 0
    conflicts: list[str] = []
    for entry in config.list_directory("decisions"):
        name = str(entry.get("name") or "")
        if entry.get("type", "file") != "file" or not name.endswith(".yml"):
            continue
        stored = config.read(f"decisions/{name}")
        if stored is None:
            continue
        try:
            record = parse_decision(stored.content)
            if decisions.import_record(record):
                imported += 1
            else:
                skipped += 1
        except (DecisionError, ConfigStoreError) as exc:
            conflicts.append(f"{name}: {exc}")
    print(f"Imported {imported} Decision(s) into {store.database.path}; {skipped} already present.")
    for conflict in conflicts:
        print(f"Conflict: {conflict}", file=sys.stderr)
    return 1 if conflicts else 0


def _companion_usage_path(output: Path, *, encrypted: bool) -> Path:
    text = str(output)
    stem = text[:-4] if text.endswith(".age") else text
    suffix = ".t3-usage.tar.gz.age" if encrypted else ".t3-usage.tar.gz"
    return Path(f"{stem}{suffix}")


def _find_companion_usage_path(input_path: Path) -> Path | None:
    text = str(input_path)
    stem = text[:-4] if text.endswith(".age") else text
    for suffix in (".t3-usage.tar.gz.age", ".t3-usage.tar.gz"):
        candidate = Path(f"{stem}{suffix}")
        if candidate.is_file():
            return candidate
    return None


STATE_WRITE_COMMANDS = frozenset({"migrate", "import-decisions", "restore"})


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = _default_db_path(getattr(args, "db_path", None))
    # Writing a Factory Host factory.db needs that factory's reservation (ADR 0188). A Local Factory database has none.
    scope = scope_for_factory_db(db_path) if args.command in STATE_WRITE_COMMANDS else None
    if scope is None:
        return _run_command(args, parser, db_path)
    return run_reserved(scope, f"Factory state {args.command}", lambda: _run_command(args, parser, db_path))


def _run_command(args: argparse.Namespace, parser: argparse.ArgumentParser, db_path: Path) -> int:
    store = FactoryStateStore(db_path=db_path)

    if args.command == "import-decisions":
        return _import_decisions(store, args)

    if args.command == "migrate":
        if args.from_dir:
            counts = store.import_json_directory(Path(args.from_dir))
        else:
            vol = _open_volume(args.volume, profile=args.profile)
            with tempfile.TemporaryDirectory(prefix="factory-state-export-") as tmpdir:
                exported = export_modal_volume_to_dir(vol, Path(tmpdir))
                print(f"Downloaded {exported} file(s) from Modal Volume '{args.volume}'.")
                counts = store.import_json_directory(Path(tmpdir))
        summary = ", ".join(f"{k}={v}" for k, v in counts.items())
        print(f"Migrated state into {db_path}: {summary}")
        return 0

    if args.command == "backup":
        encrypt = args.encrypt or bool(args.passphrase_file)
        usage_out: Path | None = None
        try:
            passphrase = _passphrase(args, confirm=not args.passphrase_file) if encrypt else None
            out = store.backup_to(args.output, passphrase)
            usage_store = T3UsageStore(store.root_dir)
            if not args.no_t3_usage and usage_store.root.is_dir():
                usage_out = usage_store.backup_archive(
                    _companion_usage_path(out, encrypted=encrypt), passphrase
                )
        except (ValueError, OSError, FileNotFoundError, NotDecryptable) as exc:
            parser.error(str(exc))
        if encrypt:
            print(f"Encrypted backup written and integrity-checked: {out} (mode 0600)")
        else:
            print(f"Backup written and integrity-checked: {out} (mode 0600)")
            print(PLAIN_BACKUP_WARNING, file=sys.stderr)
        if usage_out is not None:
            print(f"T3 usage archive written and integrity-checked: {usage_out} (mode 0600)")
        return 0

    if args.command == "restore":
        if not args.yes:
            parser.error(f"Pass --yes to confirm restoring '{args.input}' over '{db_path}'.")
        usage_restored: Path | None = None
        try:
            input_path = Path(args.input)
            usage_in: Path | None = None
            if not args.no_t3_usage:
                if args.t3_usage_archive:
                    usage_in = Path(args.t3_usage_archive)
                    if not usage_in.is_file():
                        raise FileNotFoundError(f"T3 usage archive not found: {usage_in}")
                else:
                    usage_in = _find_companion_usage_path(input_path)
            db_encrypted = is_encrypted_backup(args.input)
            usage_encrypted = bool(usage_in and looks_encrypted(usage_in.read_bytes()))
            resolved_passphrase = (
                _passphrase(args, confirm=False) if (db_encrypted or usage_encrypted) else None
            )
            store.restore_from(args.input, resolved_passphrase if db_encrypted else None)
            if usage_in is not None:
                usage_restored = T3UsageStore(store.root_dir).restore_archive(
                    usage_in, resolved_passphrase if usage_encrypted else None
                )
        except (ValueError, OSError, FileNotFoundError, NotDecryptable) as exc:
            parser.error(str(exc))
        print(f"Restored and integrity-checked: {db_path}")
        if usage_restored is not None:
            print(f"Restored and integrity-checked T3 usage store: {usage_restored}")
        return 0

    return 2
