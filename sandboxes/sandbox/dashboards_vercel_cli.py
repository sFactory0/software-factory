"""CLI for explicit Vercel submissions of the Factory dashboards."""

from __future__ import annotations

import argparse
import json

from sandbox.vercel import VercelDashboardsService, VercelHostingStore, VercelService, VercelStore
from sandbox.vercel._dashboards import project_ids


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra dashboards",
        description=(
            "Submit the two Factory dashboards to Vercel at one pinned commit, record a manual CLI "
            "release, or refresh the saved submission. A page load never creates or refreshes a deployment."
        ),
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--status", action="store_true", help="Print the saved release record only.")
    action.add_argument("--deploy", action="store_true", help="Create both deployments at --commit.")
    action.add_argument(
        "--record",
        action="store_true",
        help="Save an existing production release found by --commit's factoryCommit metadata, without deploying.",
    )
    action.add_argument("--refresh", action="store_true", help="Check the submitted deployments and production health.")
    parser.add_argument("--commit", help="Full 40-character commit for --deploy or --record.")
    parser.add_argument(
        "--recover",
        action="store_true",
        help="With --deploy, explicitly resubmit a project whose previous submission outcome is uncertain.",
    )
    return parser


def _services():
    from sandbox.apps._sqlite import resolve_cli_db_path
    from sandbox.apps._store import FactoryStateStore
    from sandbox.config import parse_env_file, resolve_factory_root
    from sandbox.projects._record_store import default_project_record_store
    from sandbox.provider_snapshots import ProviderSnapshotStore

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    env = {**dotenv, **__import__("os").environ}
    database = FactoryStateStore(db_path=resolve_cli_db_path()).database
    store = VercelStore(database)
    service = VercelService(store, VercelHostingStore(default_project_record_store()))
    dashboards = VercelDashboardsService(
        ProviderSnapshotStore(database),
        lambda: store.connection(),
        service.access_token,
        env=env,
        repository_root=root,
    )
    return dashboards


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.recover and not args.deploy:
        parser.error("--recover requires --deploy.")
    dashboards = _services()
    if not all(project_ids(dashboards.env).values()):
        print(
            "Set FACTORY_DASHBOARD_VERCEL_PROJECT_ID and FACTORY_DEPLOYER_VERCEL_PROJECT_ID "
            "to the two Vercel projects linked to this repository."
        )
        return 2
    try:
        if args.status:
            result = dashboards.status()
        elif args.refresh:
            result = dashboards.refresh()
        elif args.record:
            if not args.commit:
                print("--record requires --commit with the full 40-character revision.")
                return 2
            result = dashboards.record(args.commit)
        else:
            if not args.commit:
                print("--deploy requires --commit with the full 40-character revision.")
                return 2
            result = dashboards.deploy(args.commit, recover=args.recover)
    except Exception as exc:  # noqa: BLE001 - the CLI reports a safe provider message
        print(str(exc))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0
