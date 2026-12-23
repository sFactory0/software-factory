"""CLI for explicit Vercel submissions of the Factory dashboards."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import tempfile

from sandbox.vercel import VercelDashboardsService, VercelHostingStore, VercelService, VercelStore
from sandbox.vercel._dashboards import project_ids
from sandbox.vercel._markers import ALL_DASHBOARD_KINDS

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")
_DASHBOARD_GROUPS = (("dashboard", "vercel-dashboard"), ("deployer", "vercel-deployer"))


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
    parser.add_argument(
        "--kind",
        choices=ALL_DASHBOARD_KINDS,
        help="With --deploy, submit only this kind and save --input-fingerprint as its input marker.",
    )
    parser.add_argument(
        "--input-fingerprint",
        help="With --deploy --kind, the pinned commit's 64-character input marker for that kind.",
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


def _factory_root() -> Path:
    from sandbox.config import resolve_factory_root

    return resolve_factory_root()


def _input_fingerprints(root: Path, env: dict[str, str], commit: str) -> dict[str, str]:
    """Resolves the pinned commit's dashboard input markers for the saved Vercel release."""
    from sandbox.release_channel import (
        official_release_mode, release_channel, release_markers, resolve_release_for_deployment,
    )

    try:
        if official_release_mode(env):
            release = resolve_release_for_deployment(
                env, commit=commit, channel=release_channel(env), verify_images=False,
            )
            markers = release_markers(release.manifest)
            return {
                kind: markers[f"FACTORY_{kind.upper()}_VERCEL_FINGERPRINT"]
                for kind, _group in _DASHBOARD_GROUPS
            }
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
        resolved: dict[str, str] = {}
        for kind, group in _DASHBOARD_GROUPS:
            value = groups.get(group)
            if isinstance(value, str) and _FINGERPRINT.fullmatch(value.strip()):
                resolved[kind] = value.strip()
        return resolved
    except Exception:  # noqa: BLE001 - an unknown marker stays missing and the stack preflight refuses stale state
        return {}


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.recover and not args.deploy:
        parser.error("--recover requires --deploy.")
    if (args.kind or args.input_fingerprint) and not args.deploy:
        parser.error("--kind and --input-fingerprint require --deploy.")
    if bool(args.kind) != bool(args.input_fingerprint):
        parser.error("--kind and --input-fingerprint must be given together.")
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
            root = getattr(dashboards, "repository_root", None) or _factory_root()
            markers = _input_fingerprints(root, dashboards.env, args.commit.strip())
            kwargs = {"input_fingerprints": markers} if markers else {}
            result = dashboards.record(args.commit, **kwargs)
        else:
            if not args.commit:
                print("--deploy requires --commit with the full 40-character revision.")
                return 2
            if args.kind:
                # The Factory Backend container has no checkout, so the operator supplies the marker it resolved.
                result = dashboards.deploy(
                    args.commit, kinds=[args.kind], recover=args.recover,
                    input_fingerprints={args.kind: args.input_fingerprint},
                )
            else:
                root = getattr(dashboards, "repository_root", None) or _factory_root()
                markers = _input_fingerprints(root, dashboards.env, args.commit.strip())
                kwargs = {"recover": args.recover}
                if markers:
                    kwargs["input_fingerprints"] = markers
                result = dashboards.deploy(args.commit, **kwargs)
    except Exception as exc:  # noqa: BLE001 - the CLI reports a safe provider message
        print(str(exc))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
