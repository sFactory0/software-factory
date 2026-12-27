"""CLI for explicit Vercel submissions of the Factory Dashboard."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
import tempfile

from sandbox.vercel import VercelDashboardsService, VercelHostingStore, VercelService, VercelStore
from sandbox.vercel._dashboards import project_ids

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_DASHBOARD_GROUP = ("dashboard", "vercel-dashboard")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra dashboards",
        description=(
            "Submit the Factory Dashboard to Vercel at one pinned commit, record a manual CLI "
            "release, or refresh the saved submission. A page load never creates or refreshes a deployment."
        ),
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--status", action="store_true", help="Print the saved release record only.")
    action.add_argument("--deploy", action="store_true", help="Create the dashboard deployment at --commit.")
    action.add_argument(
        "--record",
        action="store_true",
        help="Save an existing production release found by --commit's factoryCommit metadata, without deploying.",
    )
    action.add_argument("--refresh", action="store_true", help="Check the submitted deployment and production health.")
    parser.add_argument("--commit", help="Full 40-character commit for --deploy or --record.")
    parser.add_argument(
        "--recover",
        action="store_true",
        help="With --deploy, explicitly resubmit when the previous submission outcome is uncertain.",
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
    # The mounted stack .env is authoritative over the container environment snapshot fixed at creation.
    env = {**os.environ, **dotenv}
    database = FactoryStateStore(db_path=resolve_cli_db_path()).database
    store = VercelStore(database)
    service = VercelService(store, VercelHostingStore(default_project_record_store()))
    return VercelDashboardsService(
        ProviderSnapshotStore(database),
        lambda: store.connection(),
        service.access_token,
        env=env,
        repository_root=root,
    )


def _factory_root() -> Path:
    from sandbox.config import resolve_factory_root

    return resolve_factory_root()


def _input_fingerprints(root: Path, env: dict[str, str], commit: str) -> dict[str, str]:
    """Resolves the pinned commit's dashboard input marker for the saved Vercel release."""
    from sandbox.release_channel import (
        official_release_mode, release_channel, release_markers, resolve_release_for_deployment,
    )

    try:
        if official_release_mode(env):
            release = resolve_release_for_deployment(
                env, commit=commit, channel=release_channel(env), verify_images=False,
            )
            marker = release_markers(release.manifest)["FACTORY_DASHBOARD_VERCEL_FINGERPRINT"]
            return {"dashboard": marker} if _FINGERPRINT.fullmatch(marker) else {}
        from sandbox.deployments._artifacts import plan_from_checkout
        from sandbox.deployments._ghcr import resolve_ghcr_coordinates
        from sandbox.vercel._source import export_commit
        from shared.image._dockerfile import resolve_owner

        with tempfile.TemporaryDirectory(prefix="dashboards-inputs-") as temporary:
            source = Path(temporary) / "source"
            export_commit(root, commit, source)
            owner, repo = resolve_ghcr_coordinates(env)
            plan = plan_from_checkout(
                source, owner=owner, repo=repo, dockerhub_owner=resolve_owner(env),
            )
        groups = plan.get("groups") if isinstance(plan.get("groups"), dict) else {}
        value = groups.get(_DASHBOARD_GROUP[1])
        if isinstance(value, str) and _FINGERPRINT.fullmatch(value.strip()):
            return {"dashboard": value.strip()}
        return {}
    except Exception:  # noqa: BLE001 - an unknown marker stays missing
        return {}


def execute_local(payload: dict) -> dict:
    """Runs one dashboards action against the host factory.db and Vercel connection."""
    dashboards = _services()
    if not all(project_ids(dashboards.env).values()):
        raise RuntimeError("Set FACTORY_DASHBOARD_VERCEL_PROJECT_ID to the Vercel project linked to this repository.")
    action = payload.get("action")
    commit = str(payload.get("commit") or "").strip()
    markers = payload.get("input_fingerprints") if isinstance(payload.get("input_fingerprints"), dict) else None
    if action == "status":
        return dashboards.status()
    if action == "refresh":
        return dashboards.refresh()
    if action == "record":
        return dashboards.record(commit, input_fingerprints=markers)
    if action == "deploy":
        return dashboards.deploy(commit, recover=bool(payload.get("recover")), input_fingerprints=markers)
    raise ValueError(f"Unknown dashboards action: {action!r}")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.recover and not args.deploy:
        parser.error("--recover requires --deploy.")
    if args.status or args.refresh:
        action = "status" if args.status else "refresh"
        commit = None
    else:
        if not args.commit or not _COMMIT.fullmatch(args.commit.strip()):
            parser.error("--deploy and --record require --commit with the full 40-character commit.")
        action = "deploy" if args.deploy else "record"
        commit = args.commit.strip()
    payload: dict = {"action": action, "commit": commit, "recover": args.recover}
    if action in {"deploy", "record"} and commit:
        root = _factory_root()
        from sandbox.config import parse_env_file

        dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
        markers = _input_fingerprints(root, {**dotenv, **os.environ}, commit)
        if markers:
            payload["input_fingerprints"] = markers
    from sandbox.host_operations import run_host_operation

    try:
        result = run_host_operation("dashboards", payload, local_fn=lambda body: execute_local(body))
    except Exception as exc:  # noqa: BLE001 - the CLI reports a safe provider message
        print(str(exc))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
