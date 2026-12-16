"""CLI entrypoints for deploying the Live Factory, Staging Factory, and Deployment Dashboard."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Callable

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    DEFAULT_DEPLOYER_APP_SLUG,
    DEFAULT_DEPLOYER_SUBDOMAIN,
    DEPLOYER_TARGET,
    STAGING_TARGET,
    VpsWebStackTarget,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route
from sandbox.caddy_deploy import setup_reverse_proxy
from sandbox.host_api import HOST_API_APP_SLUG, render_host_api_route, resolve_host_api_origin
from sandbox.host_api._origin import host_api_domain
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.dashboard_stack_deploy import (
    cleanup_legacy_staging_dashboard,
    deploy_vps_nextjs_stack,
    execute_remote_dashboard_deploy,
    find_dashboard_source_dir,
    find_deployer_source_dir,
    sync_dashboard_to_vps,
    sync_deployer_to_vps,
)
from sandbox.factory_reservations._remote import run_reserved
from sandbox.infra_deploy import VpsSshConfig, resolve_vps_ssh_config
from sandbox.staging_deploy import deploy_staging, teardown_staging, verify_staging_public

__all__ = [
    "DASHBOARD_TARGET",
    "DEPLOYER_TARGET",
    "STAGING_TARGET",
    "build_dashboard_deploy_parser",
    "build_dashboard_remote_env",
    "build_deployer_deploy_parser",
    "build_factory_backend_remote_env",
    "build_staging_remote_env",
    "cleanup_legacy_staging_dashboard",
    "deploy_dashboard",
    "deploy_deployer",
    "deploy_staging",
    "deployer_main",
    "execute_remote_dashboard_deploy",
    "find_dashboard_source_dir",
    "find_deployer_source_dir",
    "main",
    "sync_dashboard_to_vps",
    "sync_deployer_to_vps",
    "teardown_staging",
    "verify_staging_public",
]


def _ensure_host_api_route(
    target_cfg: VpsSshConfig,
    *,
    resolved_base: str,
    dashboard_upstream: str,
    resolved_cf: str,
    env_map: dict[str, str],
) -> tuple[bool, str]:
    """Install the authenticated ``api.<base>`` route in the wildcard Caddy site."""
    try:
        origin = resolve_host_api_origin(resolved_base, dotenv=env_map)
    except ValueError as exc:
        return False, f"Host API origin is not configured: {exc}"
    ok, msg = ensure_app_caddy_route(
        target_cfg,
        HOST_API_APP_SLUG,
        host_api_domain(origin),
        dashboard_upstream,
        base_domain=resolved_base,
        cf_dns_token=resolved_cf,
        dashboard_upstream=dashboard_upstream,
        route_content=render_host_api_route(origin),
    )
    return (ok, f"Host API origin {origin}: {msg}" if ok else f"Host API route failed: {msg}")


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
    """Deploys Factory Backend + Factory Dashboard to /opt/sandbox-dashboard and wires apex Caddy routing."""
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
            dashboard_web_upstream=DASHBOARD_TARGET.upstream,
            host_api_route=render_host_api_route(host_api_origin),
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


def deploy_deployer(
    vps_config: VpsSshConfig,
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    control_plane_url: str | None = None,
    dashboard_commit: str | None = None,
    local_build: bool = False,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Deploys dashboard-deployer/ to /opt/dashboard-deployer and wires deploy.<APPS_BASE_DOMAIN>."""
    def _wire_deployer(
        target_cfg: VpsSshConfig,
        resolved_base: str,
        upstream: str,
        resolved_cf: str,
        _env_map: dict[str, str],
        _root: Path,
    ) -> tuple[bool, str]:
        fqdn = f"{DEFAULT_DEPLOYER_SUBDOMAIN}.{resolved_base}"
        ok, msg = ensure_app_caddy_route(
            target_cfg,
            DEFAULT_DEPLOYER_APP_SLUG,
            fqdn,
            DEPLOYER_TARGET.upstream,
            base_domain=resolved_base,
            cf_dns_token=resolved_cf,
            dashboard_upstream=upstream,
            apex_cli_only=True,
        )
        if not ok:
            return False, msg
        api_ok, api_msg = _ensure_host_api_route(
            target_cfg,
            resolved_base=resolved_base,
            dashboard_upstream=upstream,
            resolved_cf=resolved_cf,
            env_map=_env_map,
        )
        return (api_ok, f"Deployment Dashboard live at https://{fqdn} ({msg}). {api_msg}" if api_ok else api_msg)

    return deploy_vps_nextjs_stack(
        vps_config,
        DEPLOYER_TARGET,
        stack_key="deployer",
        sync_fn=sync_deployer_to_vps,
        find_source_fn=find_deployer_source_dir,
        wire_caddy_fn=_wire_deployer,
        factory_root=factory_root,
        dotenv=dotenv,
        control_plane_url=control_plane_url,
        dashboard_commit=dashboard_commit,
        local_build=local_build,
        ensure_images_fn=ensure_images_fn,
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
        "--with-testing-worker",
        action="store_true",
        help="Staging only: also start the dedicated testing worker (ADR 0183).",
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
    """Builds the CLI argument parser for modal-sandbox infra deployer."""
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra deployer",
        description="Deploy the standalone Deployment Dashboard to deploy.<APPS_BASE_DOMAIN>.",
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
    return parser


def _run_stack_cli(
    parser: argparse.ArgumentParser,
    target: VpsWebStackTarget,
    runner: Callable[..., int],
    argv: list[str] | None = None,
    *,
    scope: str | None = None,
    purpose: str = "",
) -> int:
    args = parser.parse_args(argv)
    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    try:
        vps_cfg = resolve_vps_ssh_config(remote_dir=target.remote_dir, dotenv=dotenv)
    except (ValueError, FileNotFoundError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    kwargs: dict[str, object] = {"factory_root": root, "dotenv": dotenv}
    if getattr(args, "local_build", False):
        kwargs["local_build"] = True
    if getattr(args, "commit", None):
        kwargs["dashboard_commit"] = args.commit
    return run_reserved(scope, purpose, lambda: runner(vps_cfg, **kwargs), config=vps_cfg)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deploying the Factory Dashboard or the Staging Factory to the VPS."""
    parser = build_dashboard_deploy_parser()
    args = parser.parse_args(argv)
    if args.purge_data and not (args.staging and args.down):
        parser.error("--purge-data requires --staging --down")
    if args.down and not args.staging:
        parser.error("--down requires --staging")
    if args.with_testing_worker and not args.staging:
        parser.error("--with-testing-worker requires --staging")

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
        if args.with_testing_worker:
            kwargs["with_testing_worker"] = True
        return run_reserved("staging", "Staging Factory deploy", lambda: deploy_staging(vps_cfg, **kwargs), config=vps_cfg)

    kwargs = {"factory_root": root, "dotenv": dotenv}
    if args.local_build:
        kwargs["local_build"] = True
    if args.commit:
        kwargs["dashboard_commit"] = args.commit
    return run_reserved("live", "Live Factory deploy", lambda: deploy_dashboard(vps_cfg, **kwargs), config=vps_cfg)


def deployer_main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deploying the Deployment Dashboard to the VPS."""
    return _run_stack_cli(
        build_deployer_deploy_parser(), DEPLOYER_TARGET, deploy_deployer, argv,
        scope="host", purpose="Deployment Dashboard deploy",
    )


if __name__ == "__main__":
    sys.exit(main())
