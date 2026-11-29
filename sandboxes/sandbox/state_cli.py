"""CLI for migrating legacy Modal Volume state into SQLite and running online hot backups."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import tempfile
from typing import Any, Sequence

import modal

from sandbox.apps._sqlite import resolve_state_paths
from sandbox.apps._store import FactoryStateStore
from sandbox.profiles import get_client_for_profile

LEGACY_STATE_VOLUME_NAME = "factory-state-v1"
DEFAULT_HOST_DB_PATH = Path("/opt/sandbox-dashboard/.data/factory.db")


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
    if explicit:
        return Path(explicit)
    if os.environ.get("FACTORY_STATE_DB_PATH") or os.environ.get("FACTORY_STATE_DIR"):
        return resolve_state_paths()[1]
    if DEFAULT_HOST_DB_PATH.parent.is_dir():
        return DEFAULT_HOST_DB_PATH
    return resolve_state_paths()[1]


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

    bak = sub.add_parser("backup", help="Write an online integrity-checked SQLite hot backup.")
    bak.add_argument("--db-path", default=None, help="Source SQLite factory.db path.")
    bak.add_argument("--output", required=True, help="Destination backup SQLite file path.")

    rst = sub.add_parser("restore", help="Verify and restore a SQLite backup into factory.db.")
    rst.add_argument("--db-path", default=None, help="Destination SQLite factory.db path.")
    rst.add_argument("--input", required=True, help="Backup SQLite file path to restore.")
    rst.add_argument("--yes", action="store_true", help="Confirm overwriting destination factory.db.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = _default_db_path(getattr(args, "db_path", None))
    store = FactoryStateStore(db_path=db_path)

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
        out = store.backup_to(args.output)
        print(f"Backup written and integrity-checked: {out}")
        return 0

    if args.command == "restore":
        if not args.yes:
            parser.error(f"Pass --yes to confirm restoring '{args.input}' over '{db_path}'.")
        store.restore_from(args.input)
        print(f"Restored and integrity-checked: {db_path}")
        return 0

    return 2
