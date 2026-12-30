#!/usr/bin/env python3
"""Inventory or clear the retired Codex and Claude Modal working Volumes.

Run read-only inventory first; pass --delete to clear only the listed Codex/Claude working-Volume
names. Unrelated Modal Volumes are never targeted.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sandbox.apps._sqlite import resolve_cli_db_path  # noqa: E402
from sandbox.apps._store import FactoryStateStore  # noqa: E402
from sandbox.modal_signins._cleanup import (  # noqa: E402
    ProfileScope,
    clear_targets,
    configured_scopes,
    find_targets,
    inventory_report,
    retired_prefixes,
)


def _list_volume_names(scope: ProfileScope) -> list[str]:
    import modal

    volumes = modal.Volume.objects.list(environment_name=scope.environment, client=scope.client)
    return sorted(str(volume.name) for volume in volumes if getattr(volume, "name", None))


def _delete_volume(scope: ProfileScope, name: str) -> None:
    import modal

    modal.Volume.objects.delete(
        name, environment_name=scope.environment, client=scope.client, allow_missing=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clear_modal_signin_volumes.py",
        description=(
            "Inventory configured Modal Profiles for retired Codex and Claude working Volumes, or clear "
            "only those target Volumes with --delete."
        ),
    )
    parser.add_argument("--db-path", default=None, help="Factory Host factory.db path (or FACTORY_DATA_DIR).")
    parser.add_argument("--delete", action="store_true", help="Delete the listed target Volumes after inventory.")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        db_path = resolve_cli_db_path(args.db_path)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    store = FactoryStateStore(db_path=db_path)
    environ = dict(os.environ)
    prefixes = retired_prefixes(store, environ)
    scopes = configured_scopes(store, environ=environ)
    targets, views = find_targets(scopes, prefixes, _list_volume_names)
    report: dict[str, Any] = inventory_report(prefixes, scopes, targets, views)
    if args.delete:
        report["dry_run"] = False
        deleted, errors = clear_targets(targets, _delete_volume)
        report["deleted"] = deleted
        report["errors"] = errors
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Prefixes: {prefixes}")
        for entry in report["profiles"]:
            print(f"Profile {entry['profile']!r} ({entry['environment']}):")
            print(f"  volumes: {', '.join(entry['volumes']) or 'none'}")
            print(f"  targets: {', '.join(entry['targets']) or 'none'}")
        if args.delete:
            for item in report["deleted"]:
                print(f"  Deleted {item['profile']} ({item['environment']}): {item['volume']}")
            for item in report["errors"]:
                print(f"  Error {item['profile']} ({item['environment']}): {item['volume']}: {item['error']}",
                      file=sys.stderr)
            print(f"Deleted {len(report['deleted'])} target(s); errors: {len(report['errors'])}")
        else:
            print("Read-only inventory. Pass --delete to clear the listed target Volumes.")
    return 1 if report.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
