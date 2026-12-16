"""CLI argument parsing, validation, and terminal formatting for Modal sandboxes."""

import argparse
from pathlib import Path

import modal

from .config import DEFAULT_SNAPSHOT_TIMEOUT
from .formatting import (
    append_ssh_config,
    display_launch_summary,
    generate_ascii_qr,
    generate_ssh_config_snippet,
    print_access_info,
    print_snapshot_info,
)
from .launch_options import (
    LaunchArgumentParser,
    add_launch_arguments,
    explicit_cli_fields,
    launch_values,
    option_error,
)


class SnapshotTTLAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, "_snapshot_ttl_specified", True)


class SnapshotTimeoutAction(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, "_snapshot_timeout_specified", True)


def _add_target_arguments(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    parser.add_argument(
        "-r",
        "--repo",
        dest="repo",
        default=argparse.SUPPRESS if suppress_defaults else None,
        help="Target GitHub repository name (e.g. owner/repo or shorthand repo). When omitted, launches a Standalone Sandbox without repository fetch.",
    )

    test_kwargs: dict = {
        "dest": "testing",
        "action": "store_true",
        "help": "Use testing mode. The default organization's software-factory baseline keeps its repository name; other targets get a test- prefix.",
    }
    if suppress_defaults:
        test_kwargs["default"] = argparse.SUPPRESS
    parser.add_argument("--testing", "--test", **test_kwargs)


def _add_no_ssh_config(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    kwargs: dict = {
        "action": "store_true",
        "help": "Do not automatically append SSH connection details to ~/.ssh/config.",
    }
    if suppress_defaults:
        kwargs["default"] = argparse.SUPPRESS
    parser.add_argument("--no-ssh-config", **kwargs)


def _build_parser(*, suppress_defaults: bool = False) -> argparse.ArgumentParser:
    epilog = (
        "Subcommands:\n"
        "  modal-sandbox onboard                          Open the pre-dashboard Official Release onboarding wizard\n"
        "  modal-sandbox infra <deploy|dashboard|deployer|dashboards|deployment-backend|t3-host|caddy>   Manage Factory Host stacks\n"
        "  modal-sandbox deployment <status|pause|resume|refresh-config|backup|restore|import|recover>   Operate Deployment Backend\n"
        "  modal-sandbox host pin                         Pin the Factory Host's SSH key once (stored in the Factory Config Store)\n"
        "  modal-sandbox host migrate-staging-key         Re-encrypt existing staging.env files to the Staging Key (dry run by default)\n"
        "  modal-sandbox doctor credentials               Check each Factory Host and Resource Plane credential (never shows a value)\n"
        "  modal-sandbox doctor credential-locations      Report Resource Plane credentials outside staging.env (names only)\n"
        "  modal-sandbox state <migrate|import-decisions|backup|restore>   Migrate state, import Decisions, and backup/restore SQLite\n"
        "  modal-sandbox workstation [--json]             Show this workstation's identity and capabilities\n"
        "  modal-sandbox openshell <dockerfile|context|reference>   Render the OpenShell image, or print its published GHCR reference\n"
        "  modal-sandbox t3-usage <import|verify|status|compact|prune|backup|restore>   Manage Factory Host T3 usage store\n"
        "  modal-sandbox projects <connect|detect|provision|sync|verify|retry|migrate-manifests> Register projects, detect services, sync payload files, verify and record features\n"
        "  modal-sandbox automations <register|check>     Register or check a Factory Automation Task\n"
        "  modal-sandbox create-app [OPTIONS]             Scaffold a new Next.js / Expo application\n"
        "  modal-sandbox deploy-app [OPTIONS]             Deploy a Hosted App to the VPS"
    )
    if suppress_defaults:
        parser: argparse.ArgumentParser = argparse.ArgumentParser(
            add_help=False,
            argument_default=argparse.SUPPRESS,
        )
    else:
        parser = LaunchArgumentParser(
            description="Launch a repository in a Modal Sandbox (Standard Container or Linux VM) with SSH & Cloudflare Ingress",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=epilog,
            suppress_parser_factory=lambda: _build_parser(suppress_defaults=True),
        )

    def _d(val: object) -> dict:
        return {"default": argparse.SUPPRESS} if suppress_defaults else {"default": val}

    def _flag() -> dict:
        return {"default": argparse.SUPPRESS} if suppress_defaults else {}

    # Remote execution flags
    parser.add_argument(
        "--remote",
        action="store_true",
        help="Delegate execution to the Factory Backend.",
        **_flag(),
    )
    parser.add_argument(
        "--endpoint-url",
        metavar="URL",
        help="Factory Backend endpoint for --remote (default https://api.<APPS_BASE_DOMAIN>, the host API; MODAL_SANDBOX_ENDPOINT_URL overrides it).",
        **_d(None),
    )

    # Filesystem Snapshot capture flags
    parser.add_argument(
        "--snapshot",
        metavar="SANDBOX_ID",
        help="Capture a root filesystem snapshot of an active sandbox by ID.",
        **_d(None),
    )
    parser.add_argument(
        "--from-snapshot",
        metavar="IMAGE_ID",
        help="Launch a new sandbox restored from a filesystem snapshot image ID.",
        **_d(None),
    )
    parser.add_argument(
        "--snapshot-ttl",
        type=int,
        metavar="DAYS",
        action=SnapshotTTLAction,
        help="Snapshot retention time in days (default: 30 days).",
        **_d(30),
    )
    parser.add_argument(
        "--snapshot-timeout",
        type=int,
        metavar="SECONDS",
        action=SnapshotTimeoutAction,
        help=f"Snapshot filesystem capture timeout in seconds (default: {DEFAULT_SNAPSHOT_TIMEOUT}s).",
        **_d(DEFAULT_SNAPSHOT_TIMEOUT),
    )
    parser.add_argument(
        "--terminate",
        action="store_true",
        help="Terminate the target sandbox immediately after snapshot capture.",
        **_flag(),
    )

    # Standard sandbox launcher options: the target is written here, the Launch Options come from the registry.
    parser.add_argument(
        "-n",
        "--name",
        dest="name",
        help="Instance name for standalone launches without a repository (e.g. standalone-my-box).",
        **_d(None),
    )
    parser.add_argument(
        "-b",
        "--github-branch",
        help="Git branch to checkout. Only branches are supported (not tags or commits). Default: main",
        **_d("main"),
    )
    add_launch_arguments(
        parser,
        after={
            "full_clone": lambda p: _add_target_arguments(p, suppress_defaults=suppress_defaults),
            "no_cloudflare": lambda p: _add_no_ssh_config(p, suppress_defaults=suppress_defaults),
        },
        suppress_defaults=suppress_defaults,
    )
    return parser


def create_parser() -> argparse.ArgumentParser:
    return _build_parser(suppress_defaults=False)


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.endpoint_url and not args.remote:
        parser.error("--endpoint-url can only be used with --remote.")

    if args.snapshot:
        if args.from_snapshot:
            parser.error("--snapshot and --from-snapshot cannot be used together.")
        if args.repo:
            parser.error("--snapshot cannot be used with -r/--repo.")
        if args.name:
            parser.error("--snapshot cannot be used with --name.")
        if args.testing:
            parser.error("--snapshot cannot be used with --testing.")
        if args.vm:
            parser.error("--snapshot cannot be used with --vm.")
        if args.memory is not None:
            parser.error("--snapshot cannot be used with --memory.")
        if args.no_cloudflare:
            parser.error("--snapshot cannot be used with --no-cloudflare.")
        if args.github_branch != "main":
            parser.error("--snapshot cannot be used with --github-branch.")
        if args.snapshot_ttl <= 0:
            parser.error("--snapshot-ttl must be a positive integer.")
        if getattr(args, "snapshot_timeout", DEFAULT_SNAPSHOT_TIMEOUT) <= 0:
            parser.error("--snapshot-timeout must be a positive integer.")
        if (
            args.react_native
            or args.modal
            or getattr(args, "profile", None)
            or args.sops
            or getattr(args, "xfce", False)
            or args.full_clone
            or getattr(args, "no_ssh_config", False)
        ):
            parser.error("--snapshot cannot be used with launch configuration arguments.")
    else:
        if args.terminate:
            parser.error("--terminate can only be used with --snapshot.")
        if getattr(args, "_snapshot_ttl_specified", False):
            parser.error("--snapshot-ttl can only be used with --snapshot.")
        if getattr(args, "_snapshot_timeout_specified", False):
            parser.error("--snapshot-timeout can only be used with --snapshot.")
        if args.repo and args.name:
            parser.error(
                "--name cannot be used with -r/--repo: --name is strictly for standalone launches without -r/--repo."
            )
        if args.from_snapshot and not args.repo and not args.name:
            parser.error("--name is required when launching from a snapshot without -r/--repo.")
        if not args.repo and not args.name:
            parser.error("--name is required when launching without -r/--repo.")
        if not args.repo and args.github_branch != "main":
            parser.error("--github-branch cannot be used without -r/--repo.")
        if not args.repo and args.testing:
            parser.error("--testing cannot be used without -r/--repo.")
        if args.from_snapshot and args.full_clone:
            parser.error("--full-clone cannot be used with --from-snapshot.")
        if not args.repo and args.full_clone:
            parser.error("--full-clone cannot be used without -r/--repo.")
        message = option_error(launch_values(args), command_line=True)
        if message:
            parser.error(message)


def capture_snapshot(
    sandbox_id: str,
    ttl_days: int = 30,
    terminate: bool = False,
    timeout: int = DEFAULT_SNAPSHOT_TIMEOUT,
) -> str:
    from sandbox.snapshots import capture_sandbox_snapshot

    result = capture_sandbox_snapshot(
        sandbox_id=sandbox_id,
        ttl_days=ttl_days,
        terminate=terminate,
        timeout=timeout,
        echo=True,
    )
    return result.image_id
