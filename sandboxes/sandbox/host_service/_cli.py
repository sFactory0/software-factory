"""``modal-sandbox host-service``: install, update, roll back, cut over, undo, and inspect the host service (ADR 0248)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from sandbox.backend_addresses import HOST_SERVICE_ROLES
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.factory_reservations._remote import run_reserved


def _add_release_source(command: argparse.ArgumentParser) -> None:
    source = command.add_mutually_exclusive_group()
    source.add_argument("--version", help="Official Release version tag such as v1.2.3; default is latest.")
    source.add_argument("--commit", help="Full 40-character commit published by an Official Release.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox host-service",
        description=(
            "Install, update, roll back, cut over to, undo, or inspect the Factory Backend as a systemd host "
            "service on the Factory Host from a verified Official Release archive (ADR 0248)."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("install", "Install a release on a fresh host-service role."),
        ("update", "Install a newer release and retain the previous one for rollback."),
        ("rollback", "Restore the retained previous release without touching the data directory."),
        ("status", "Print the saved host-service release state."),
        (
            "cutover",
            "Cut a role over from its Docker container and Caddy routes to the host service, or restore the container path with --undo.",
        ),
    ):
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.add_argument(
            "--role",
            required=True,
            choices=HOST_SERVICE_ROLES,
            help="Role to manage: live (Production Factory) or staging (Preview Factory).",
        )
        if name in ("install", "update", "cutover"):
            _add_release_source(command)
        if name == "cutover":
            command.add_argument(
                "--undo",
                action="store_true",
                help="Stop/disable the host-service unit, restore the previous container routes, and start the old container.",
            )
    return parser


def _build_manager(args: argparse.Namespace):
    from sandbox.host_service._installer import HostServiceManager
    from sandbox.host_service._paths import HostServiceLayout
    from sandbox.host_service._transport import SshHost
    from sandbox.infra_deploy import resolve_vps_ssh_config
    from sandbox.release_channel import release_channel

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    values = {**dotenv, **os.environ}
    config = resolve_vps_ssh_config(dotenv=dotenv)
    layout = HostServiceLayout.from_values(values)
    transport = SshHost(config)
    return HostServiceManager(
        transport=transport,
        factory_root=root,
        env_map=values,
        role=args.role,
        channel=release_channel(values),
        layout=layout,
        log_cb=lambda line: print(line, file=sys.stderr),
    )


def _reservation_config(manager: object) -> object | None:
    transport = getattr(manager, "_transport", None)
    return getattr(transport, "_config", None)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    action = args.command
    if action == "cutover" and args.undo and (args.version or args.commit):
        parser.error("cutover --undo cannot be combined with --version or --commit")
    try:
        manager = _build_manager(args)
        if action == "status":
            result = manager.status()
        else:
            if action == "install":
                purpose = "Factory Backend host-service install"
                call = lambda: manager.install(version=args.version, commit=args.commit)  # noqa: E731
            elif action == "update":
                purpose = "Factory Backend host-service update"
                call = lambda: manager.update(version=args.version, commit=args.commit)  # noqa: E731
            elif action == "rollback":
                purpose = "Factory Backend host-service rollback"
                call = manager.rollback
            else:
                purpose = (
                    "Factory Backend host-service undo" if args.undo else "Factory Backend host-service cutover"
                )
                call = lambda: manager.cutover(  # noqa: E731
                    version=args.version, commit=args.commit, undo=args.undo
                )
            result = run_reserved(args.role, purpose, call, config=_reservation_config(manager))
            if isinstance(result, int):
                return result
    except Exception as exc:  # noqa: BLE001 - CLI reports one safe host-service error
        print(f"❌ Host service {action} failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
