"""CLI entrypoints for deploying the Live and Preview Factory stacks to the Factory Host."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time
from typing import Callable

import httpx

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    STAGING_TARGET,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
    emit_log,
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
from sandbox.deployments._usage_canary import UsageIngressError, verify_public_usage
from sandbox.factory_reservations._remote import run_reserved
from sandbox.infra_deploy import VpsSshConfig, resolve_vps_ssh_config
from sandbox.staging_deploy import deploy_staging, teardown_staging, verify_preview_backend

__all__ = [
    "DASHBOARD_TARGET",
    "STAGING_TARGET",
    "build_dashboard_deploy_parser",
    "build_dashboard_remote_env",
    "build_factory_backend_remote_env",
    "build_staging_remote_env",
    "cleanup_legacy_staging_dashboard",
    "deploy_dashboard",
    "deploy_staging",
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


USAGE_CANARY_DEADLINE_SECONDS = 120.0
USAGE_CANARY_RETRY_SECONDS = 3.0
BACKEND_VERSION_DEADLINE_SECONDS = 120.0
BACKEND_VERSION_RETRY_SECONDS = 3.0


def _verify_usage_canary(
    origin: str,
    auth: tuple[str, str],
    *,
    deadline_seconds: float,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Retries the public usage canary 3 seconds apart until the deadline, as verify_preview_backend does."""
    stop_at = time.monotonic() + deadline_seconds
    last_error = "no response"
    while True:
        try:
            verify_public_usage(origin, auth, timeout=15)
            return
        except (httpx.HTTPError, ValueError, RuntimeError, UsageIngressError) as exc:
            last_error = str(exc)
        if time.monotonic() >= stop_at:
            raise RuntimeError(f"Public T3 usage routing did not verify at {origin}: {last_error}")
        sleep(USAGE_CANARY_RETRY_SECONDS)


def _check_backend_version(
    origin: str,
    auth: tuple[str, str],
    expected_commit: str,
    *,
    timeout: float = 15.0,
) -> None:
    """Requests authenticated GET /api/version and asserts commit equals expected_commit (ADR 0233)."""
    url = f"{origin.rstrip('/')}/api/version"
    response = httpx.get(url, auth=auth, timeout=timeout, follow_redirects=False)
    if response.status_code != 200:
        snippet = response.text.strip()[:200]
        detail = f": {snippet}" if snippet else ""
        raise RuntimeError(f"/api/version request failed (HTTP {response.status_code}){detail}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("/api/version returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("/api/version returned a non-object JSON payload.")
    actual = payload.get("commit")
    if not isinstance(actual, str) or not actual.strip():
        raise RuntimeError(f"/api/version reports no commit, expected {expected_commit}.")
    if actual != expected_commit:
        raise RuntimeError(f"/api/version reports commit {actual!r}, expected {expected_commit}.")


def _verify_backend_version(
    origin: str,
    auth: tuple[str, str],
    expected_commit: str | None,
    *,
    deadline_seconds: float,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Retries authenticated GET /api/version 3 seconds apart until it reports expected_commit."""
    expected = (expected_commit or "").strip()
    if not expected or expected == "unknown":
        raise RuntimeError(
            "Cannot verify Factory Backend /api/version: expected full commit SHA is missing or unknown."
        )
    stop_at = time.monotonic() + deadline_seconds
    last_error = "no response"
    while True:
        try:
            _check_backend_version(origin, auth, expected, timeout=15)
            return
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            last_error = str(exc)
        if time.monotonic() >= stop_at:
            raise RuntimeError(f"Factory Backend version did not verify at {origin}: {last_error}")
        sleep(BACKEND_VERSION_RETRY_SECONDS)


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
    """Deploys the Factory Backend and host API/CLI routes to /opt/sandbox-dashboard, then proves usage routing and /api/version."""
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

    def _resolve_api_origin(resolved_base: str) -> str:
        root = factory_root or resolve_factory_root()
        env_map = dotenv if dotenv is not None else (parse_env_file(root / ".env") if (root / ".env").is_file() else {})
        return resolve_host_api_origin(resolved_base, dotenv=env_map)

    def _verify_usage(resolved_base: str, creds: dict[str, str]) -> None:
        """Proves /api/t3-usage/* reaches the Factory Backend on the Factory Host API origin sandboxes use (ADR 0215)."""
        origin = _resolve_api_origin(resolved_base)
        _verify_usage_canary(
            origin,
            (creds["WEB_UI_USERNAME"], creds["WEB_UI_PASSWORD"]),
            deadline_seconds=USAGE_CANARY_DEADLINE_SECONDS,
        )
        emit_log(f"   ✓ Public T3 usage routing verified at {origin}", log_cb=log_cb)

    def _verify_version(resolved_base: str, creds: dict[str, str], resolved_full_commit: str | None) -> None:
        """Proves authenticated GET /api/version serves the expected commit before legacy cleanup (ADR 0233)."""
        origin = _resolve_api_origin(resolved_base)
        _verify_backend_version(
            origin,
            (creds["WEB_UI_USERNAME"], creds["WEB_UI_PASSWORD"]),
            resolved_full_commit,
            deadline_seconds=BACKEND_VERSION_DEADLINE_SECONDS,
        )
        emit_log(
            f"   ✓ Factory Backend /api/version verified at {origin} ({(resolved_full_commit or '').strip()[:7]})",
            log_cb=log_cb,
        )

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
        after_wire_fn=_verify_usage,
        verify_commit_fn=_verify_version,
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



if __name__ == "__main__":
    sys.exit(main())
