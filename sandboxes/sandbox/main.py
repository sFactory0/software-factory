"""CLI entrypoint for launching and managing Modal sandboxes (local or remote)."""

import argparse
import base64
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

import modal

# Ensure repository root is on sys.path for shared imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.image import (
    build_sandbox_image,
    load_ssh_pub_key,
)
from sandbox.config import (
    DEFAULT_SNAPSHOT_TIMEOUT,
    parse_env_file,
    resolve_factory_root,
    resolve_web_ui_credentials,
)
from sandbox.launch_options import (
    RETAINED_RUNTIME_FIELDS,
    explicit_cli_fields,
    launch_values,
    resolve_snapshot_launch_request,
)
from sandbox.cli import (
    append_ssh_config,
    capture_snapshot,
    create_parser,
    display_launch_summary,
    print_access_info,
    print_snapshot_info,
    validate_args,
)
from sandbox.core import (
    LaunchRequest,
)
from sandbox.launcher import launch_sandbox


REMOTE_REQUEST_TIMEOUT_SECS = 180
# A remote launch is one synchronous request: the Factory Backend builds the environment, starts the sandbox
# and waits for T3 before it answers, which takes longer than an ordinary request.
REMOTE_LAUNCH_TIMEOUT_SECS = 30 * 60


def _timed_out(exc: BaseException) -> bool:
    return isinstance(getattr(exc, "reason", exc), TimeoutError)


def run_remote_request(
    endpoint_url: str, path: str, payload: dict, *, timeout: int = REMOTE_REQUEST_TIMEOUT_SECS
) -> dict:
    """Sends a synchronous JSON POST request to the Factory Backend and waits up to `timeout` seconds."""
    target_url = endpoint_url.rstrip("/") + path
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    creds_dict = resolve_web_ui_credentials(repo_root=resolve_factory_root(), enforce=False)
    user = creds_dict.get("WEB_UI_USERNAME")
    passwd = creds_dict.get("WEB_UI_PASSWORD")
    if not user or not passwd:
        raise ValueError(
            "Factory Backend requests require WEB_UI_USERNAME and WEB_UI_PASSWORD to be set in environment or .env."
        )

    creds = base64.b64encode(f"{user}:{passwd}".encode("utf-8")).decode("utf-8")
    headers["Authorization"] = f"Basic {creds}"

    req = urllib.request.Request(target_url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_body = resp.read().decode("utf-8")
            return json.loads(resp_body)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8")
        try:
            detail = json.loads(err_body).get("detail", err_body)
        except Exception:
            detail = err_body
        raise RuntimeError(f"Factory Backend error ({exc.code}): {detail}") from exc
    except Exception as exc:
        if _timed_out(exc):
            raise RuntimeError(
                f"Factory Backend did not answer within {timeout}s. The {path} request may still be running there; "
                "check the Factory Dashboard before you retry, so the sandbox is not launched twice."
            ) from exc
        raise RuntimeError(f"Failed to communicate with Factory Backend: {exc}") from exc


def _snapshot_cli_payload(args: argparse.Namespace) -> dict[str, object]:
    """Builds a /launch payload for --from-snapshot with only explicitly passed flags."""
    explicit = explicit_cli_fields(args)
    payload: dict[str, object] = {"from_snapshot": args.from_snapshot}
    if args.name is not None:
        payload["name"] = args.name
    if args.repo is not None:
        payload["repo"] = args.repo
    if args.profile is not None:
        payload["profile"] = args.profile
    if explicit is not None:
        if "github_branch" in explicit:
            payload["github_branch"] = args.github_branch
        for field in (*RETAINED_RUNTIME_FIELDS, "full_clone"):
            if field in explicit:
                payload[field] = getattr(args, field)
        return payload
    defaults = LaunchRequest.model_fields
    for field in (*RETAINED_RUNTIME_FIELDS, "full_clone"):
        value = getattr(args, field, defaults[field].default)
        if value != defaults[field].default:
            payload[field] = value
    return payload


def run_remote_launch(args: argparse.Namespace, parser: argparse.ArgumentParser | None = None) -> None:
    """Delegates sandbox launch or snapshot capture to the Factory Backend."""
    from sandbox.config import resolve_factory_endpoint
    endpoint_url = args.endpoint_url or resolve_factory_endpoint(parse_env_file(resolve_factory_root() / ".env"))
    if not endpoint_url:
        msg = "--remote requires --endpoint-url or APPS_BASE_DOMAIN (or the contributor MODAL_SANDBOX_ENDPOINT_URL override)."
        if parser:
            parser.error(msg)
        raise ValueError(msg)

    if args.snapshot:
        print(f"📡 Delegating snapshot capture for {args.snapshot} to {endpoint_url}...")
        payload = {
            "sandbox_id": args.snapshot,
            "ttl_days": args.snapshot_ttl,
            "terminate": args.terminate,
            "timeout": getattr(args, "snapshot_timeout", DEFAULT_SNAPSHOT_TIMEOUT),
        }
        res = run_remote_request(endpoint_url, "/snapshot", payload)
        print_snapshot_info(
            sandbox_id=res["sandbox_id"],
            image_id=res["image_id"],
            ttl_days=res["ttl_days"],
            ttl_seconds=res.get("ttl_seconds"),
            terminate=res.get("terminated", False),
        )
        return

    print(f"📡 Delegating sandbox launch to {endpoint_url}...")
    if args.from_snapshot:
        payload = _snapshot_cli_payload(args)
    else:
        payload = {
            "repo": args.repo,
            "testing": args.testing,
            "github_branch": args.github_branch,
            "name": args.name,
            "from_snapshot": args.from_snapshot,
            **launch_values(args),
        }
    data = run_remote_request(endpoint_url, "/launch", payload, timeout=REMOTE_LAUNCH_TIMEOUT_SECS)
    display_launch_summary(data, register_ssh=not getattr(args, "no_ssh_config", False))


def run_sandbox_launch(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser | None = None,
    repo_root: Path | None = None,
) -> None:
    """Launches a sandbox locally using the Modal client SDK."""
    if args.remote:
        run_remote_launch(args, parser=parser)
        return

    if parser is None:
        parser = create_parser()

    source_config = None
    if args.from_snapshot:
        req = LaunchRequest.model_validate(_snapshot_cli_payload(args))
        try:
            req, source_config = resolve_snapshot_launch_request(req)
        except (ValueError, FileNotFoundError) as exc:
            parser.error(str(exc))
    else:
        req = LaunchRequest(
            repo=args.repo,
            testing=args.testing,
            github_branch=args.github_branch,
            name=args.name,
            from_snapshot=args.from_snapshot,
            **launch_values(args),
        )

    try:
        sandbox, result = launch_sandbox(
            req,
            repo_root=repo_root,
            build_image_fn=build_sandbox_image,
            load_pubkey_fn=load_ssh_pub_key,
        )
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    except modal.exception.AlreadyExistsError as exc:
        print(
            f"❌ Sandbox already exists and is running: {exc}",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        from sandbox.apps._features import features_from_launch
        from sandbox.apps._store import get_default_store

        get_default_store().record_sandbox_features(
            features_from_launch(
                req,
                result,
                origin="snapshot" if req.from_snapshot else "cli",
                profile=req.profile,
                source_config=source_config,
            )
        )
    except Exception as exc:
        warning = (
            "Sandbox launched and is running, but its launch configuration could not be saved "
            f"({exc}). Snapshot capture is blocked for this sandbox; relaunch to enable snapshots."
        )
        result.launch_config_recorded = False
        result.launch_config_warning = warning

    display_launch_summary(
        result,
        sandbox=sandbox,
        register_ssh=not getattr(args, "no_ssh_config", False),
    )


def _build_infra_help_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra",
        description="Manage Resource Plane, Factory Dashboard, Deployment Dashboard, Factory Host T3, and Host Ingress Proxy on the VPS.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", metavar="<subcommand>")
    subparsers.add_parser("deploy", help="Deploy Resource Plane (PostgreSQL & S3) and Resources Dashboard to the VPS via SSH.")
    subparsers.add_parser("dashboard", help="Deploy the Next.js Factory Dashboard and configure Caddy apex routing.")
    subparsers.add_parser("deployer", help="Deploy the standalone Next.js Deployment Dashboard to deploy.<APPS_BASE_DOMAIN>.")
    subparsers.add_parser("dashboards", help="Submit or refresh the two Vercel-hosted dashboards at one pinned commit.")
    subparsers.add_parser("caddy", help="Configure Host Ingress Proxy (/opt/caddy) and backup/restore config.")
    subparsers.add_parser("deployment-backend", help="Bootstrap or upgrade the independent host Deployment Backend.")
    subparsers.add_parser("t3-host", help="Deploy the Factory Host's persistent T3 Code Server at t3.<APPS_BASE_DOMAIN>.")
    return parser


def run_infra_cli(argv: list[str]) -> int:
    """Dispatches `modal-sandbox infra <deploy|dashboard|deployer|caddy>` without implicit deploy."""
    if argv and argv[0] == "deploy":
        from sandbox.infra_deploy import main as infra_main
        return infra_main(argv[1:])
    if argv and argv[0] == "dashboard":
        from sandbox.dashboard_deploy import main as dashboard_main
        return dashboard_main(argv[1:])
    if argv and argv[0] == "deployer":
        from sandbox.dashboard_deploy import deployer_main
        return deployer_main(argv[1:])
    if argv and argv[0] == "dashboards":
        from sandbox.dashboards_vercel_cli import main as dashboards_main
        return dashboards_main(argv[1:])
    if argv and argv[0] == "caddy":
        from sandbox.caddy_deploy import main as caddy_main
        return caddy_main(argv[1:])
    if argv and argv[0] == "t3-host":
        from sandbox.t3_host_deploy import main as t3_host_main
        return t3_host_main(argv[1:])
    if argv and argv[0] == "deployment-backend":
        from sandbox.deployment_cli._infra import main as deployment_main
        return deployment_main(argv[1:])

    parser = _build_infra_help_parser()
    if not argv:
        parser.print_help(sys.stderr)
        return 2
    if argv[0] in ("-h", "--help"):
        parser.print_help()
        return 0
    parser.error(f"Unknown infra subcommand '{argv[0]}'. Choose from: deploy, dashboard, deployer, dashboards, caddy, deployment-backend, t3-host.")
    return 2


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "automations":
        from sandbox.automations_cli import main as automations_main
        sys.exit(automations_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "projects":
        from sandbox.projects._cli import main as projects_main
        sys.exit(projects_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "create-app":
        from scripts.create_app import main as create_app_main
        sys.exit(create_app_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "deploy-app":
        from scripts.deploy_app import main as deploy_app_main
        sys.exit(deploy_app_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "onboard":
        from sandbox.onboarding._cli import main as onboarding_main
        sys.exit(onboarding_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "infra":
        sys.exit(run_infra_cli(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "host":
        from sandbox.host_key._pin_cli import main as host_main
        sys.exit(host_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "doctor":
        from sandbox.host_key._doctor import main as doctor_main
        sys.exit(doctor_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "state":
        from sandbox.state_cli import main as state_main
        sys.exit(state_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "workstation":
        from sandbox.workstation._cli import main as workstation_main
        sys.exit(workstation_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "openshell":
        from sandbox.openshell._cli import main as openshell_main
        sys.exit(openshell_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "t3-usage":
        from sandbox.t3_usage._cli import main as t3_usage_main
        sys.exit(t3_usage_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "reservation":
        from sandbox.factory_reservations._cli import main as reservation_main
        sys.exit(reservation_main(sys.argv[2:]))

    if len(sys.argv) > 1 and sys.argv[1] == "deployment":
        from sandbox.deployment_cli import main as deployment_main
        sys.exit(deployment_main(sys.argv[2:]))

    parser = create_parser()
    args = parser.parse_args()
    validate_args(parser, args)

    if args.snapshot and not args.remote:
        try:
            capture_snapshot(
                sandbox_id=args.snapshot,
                ttl_days=args.snapshot_ttl,
                terminate=args.terminate,
                timeout=getattr(args, "snapshot_timeout", DEFAULT_SNAPSHOT_TIMEOUT),
            )
        except ValueError as exc:
            parser.error(str(exc))
        return

    run_sandbox_launch(args, parser=parser)


if __name__ == "__main__":
    main()
