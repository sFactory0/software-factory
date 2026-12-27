"""CLI entrypoints for deploying the Live Factory, Staging Factory, and Deployment Dashboard."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Callable

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    STAGING_TARGET,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
)
from sandbox.backend_addresses import factory_backend_upstream
from sandbox.caddy_deploy import setup_reverse_proxy
from sandbox.host_api import render_host_api_route, resolve_host_api_origin
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.dashboard_stack_deploy import (
    cleanup_legacy_staging_dashboard,
    deploy_vps_nextjs_stack,
    execute_remote_dashboard_deploy,
    find_dashboard_source_dir,
    sync_dashboard_to_vps,
)
from sandbox.factory_reservations._remote import run_reserved
from sandbox.infra_deploy import VpsSshConfig, resolve_vps_ssh_config
from sandbox.staging_deploy import deploy_staging, teardown_staging, verify_preview_backend

__all__ = [
    "DASHBOARD_TARGET",
    "STAGING_TARGET",
    "build_dashboard_deploy_parser",
    "build_dashboard_remote_env",
    "build_deployer_deploy_parser",
    "build_factory_backend_remote_env",
    "build_staging_remote_env",
    "cleanup_legacy_staging_dashboard",
    "deploy_dashboard",
    "deploy_staging",
    "deployer_main",
    "execute_remote_dashboard_deploy",
    "find_dashboard_source_dir",
    "main",
    "sync_dashboard_to_vps",
    "teardown_staging",
    "verify_preview_backend",
]


def _secrets_store_upstream(root_env: dict[str, str]) -> str | None:
    """The Secrets Store upstream (ADR 0241): the process environment first, then the root .env; blank is unset."""
    for raw in (os.environ.get("SECRETS_STORE_UPSTREAM"), root_env.get("SECRETS_STORE_UPSTREAM")):
        if raw and raw.strip():
            return raw.strip()
    return None


def deploy_dashboard(
    vps_config: VpsSshConfig,
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    control_plane_url: str | None = None,
    dashboard_commit: str | None = None,
    local_build: bool = False,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    services: tuple[str, ...] = (),
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Deploys the Factory Backend and host API/CLI routes to /opt/sandbox-dashboard without a host web fallback."""
    def _wire_apex(
        target_cfg: VpsSshConfig,
        resolved_base: str,
        upstream: str,
        resolved_cf: str,
        env_map: dict[str, str],
        root: Path,
    ) -> tuple[bool, str]:
        try:
            host_api_origin = resolve_host_api_origin(resolved_base, dotenv=env_map)
        except ValueError as exc:
            return False, f"Host API origin is not configured: {exc}"
        ok, msg = setup_reverse_proxy(
            vps_config=target_cfg,
            wildcard=True,
            base_domain=resolved_base,
            cf_dns_token=resolved_cf,
            dashboard=True,
            dashboard_upstream=upstream,
            host_api_route=render_host_api_route(
                host_api_origin,
                factory_upstream=factory_backend_upstream(env_map),
                secrets_store_upstream=_secrets_store_upstream(env_map),
                base_domain=resolved_base,
            ),
            dotenv=env_map,
            env_file_path=root / ".env",
            source_dir=root / "resource-plane" / "caddy",
        )
        return (ok, msg if ok else f"Apex routing failed: {msg}")

    return deploy_vps_nextjs_stack(
        vps_config,
        DASHBOARD_TARGET,
        stack_key="dashboard",
        sync_fn=sync_dashboard_to_vps,
        find_source_fn=find_dashboard_source_dir,
        wire_caddy_fn=_wire_apex,
        factory_root=factory_root,
        dotenv=dotenv,
        control_plane_url=control_plane_url,
        dashboard_commit=dashboard_commit,
        local_build=local_build,
        ensure_images_fn=ensure_images_fn,
        services=services,
        stream=stream,
        log_cb=log_cb,
    )


def build_dashboard_deploy_parser() -> argparse.ArgumentParser:
    """Builds the CLI argument parser for modal-sandbox infra dashboard."""
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra dashboard",
        description="Deploy Factory Backend and Factory Dashboard to the App Base Domain.",
    )
    parser.add_argument(
        "--local-build",
        action="store_true",
        help="Upload sources and build Docker images directly on the VPS instead of pulling prebuilt GHCR images.",
    )
    parser.add_argument(
        "--commit",
        default=None,
        help="Deploy images for a specific Git commit SHA (default: local HEAD).",
    )
    parser.add_argument(
        "--staging",
        action="store_true",
        help="Deploy the isolated Staging Factory to staging.<APPS_BASE_DOMAIN> instead of the Live Factory.",
    )
    parser.add_argument(
        "--down",
        action="store_true",
        help="Staging only: stop the Staging Factory and remove its Caddy route.",
    )
    parser.add_argument(
        "--purge-data",
        action="store_true",
        help="With --staging --down: also remove the Staging Factory's state directories.",
    )
    return parser


def build_deployer_deploy_parser() -> argparse.ArgumentParser:
    """Builds the help parser for the retired modal-sandbox infra deployer command."""
    return argparse.ArgumentParser(
        prog="modal-sandbox infra deployer",
        description=(
            "Retired: the Deployment Dashboard is hosted on Vercel at deploy.<APPS_BASE_DOMAIN>. "
            "Use Factory Settings → Deployment → Deploy Core Deployment Stack, "
            "`modal-sandbox infra deployment-backend upgrade --commit <sha>`, or "
            "`modal-sandbox infra dashboards --deploy --commit <sha>` / `--refresh`."
        ),
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deploying the Factory Dashboard or the Staging Factory to the VPS."""
    parser = build_dashboard_deploy_parser()
    args = parser.parse_args(argv)
    if args.purge_data and not (args.staging and args.down):
        parser.error("--purge-data requires --staging --down")
    if args.down and not args.staging:
        parser.error("--down requires --staging")

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    target = STAGING_TARGET if args.staging else DASHBOARD_TARGET
    try:
        vps_cfg = resolve_vps_ssh_config(remote_dir=target.remote_dir, dotenv=dotenv)
    except (ValueError, FileNotFoundError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    if args.staging:
        if args.down:
            return run_reserved(
                "staging", "Staging Factory teardown",
                lambda: teardown_staging(vps_cfg, purge_data=args.purge_data), config=vps_cfg,
            )
        kwargs: dict[str, object] = {"factory_root": root, "dotenv": dotenv}
        if args.local_build:
            kwargs["local_build"] = True
        if args.commit:
            kwargs["dashboard_commit"] = args.commit
        return run_reserved("staging", "Staging Factory deploy", lambda: deploy_staging(vps_cfg, **kwargs), config=vps_cfg)

    kwargs = {"factory_root": root, "dotenv": dotenv}
    if args.local_build:
        kwargs["local_build"] = True
    if args.commit:
        kwargs["dashboard_commit"] = args.commit
    return run_reserved("live", "Live Factory deploy", lambda: deploy_dashboard(vps_cfg, **kwargs), config=vps_cfg)


def deployer_main(argv: list[str] | None = None) -> int:
    """Refuses the retired Host Deployment Dashboard deploy command with the Vercel guidance."""
    if any(arg in ("-h", "--help") for arg in (argv or ())):
        build_deployer_deploy_parser().print_help()
        return 0
    print(
        "❌ `modal-sandbox infra deployer` is retired: the Deployment Dashboard is hosted on Vercel at "
        "https://deploy.<APPS_BASE_DOMAIN> and the Factory Host web fallback is no longer deployed.\n"
        "Use Factory Settings → Deployment → Deploy Core Deployment Stack in the Factory Dashboard, "
        "`modal-sandbox infra deployment-backend upgrade --commit <sha>`, or "
        "`modal-sandbox infra dashboards --deploy --commit <sha>` / `--refresh`.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
