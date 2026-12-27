"""Deployment of the Factory Host's persistent T3 Code Server.

The server is the host's own T3 instance, not a Development Sandbox: it keeps its state
under /opt/t3-host/state, mounts the operator's home and /opt, and can reach host services
through the Docker socket. The Factory Backend shares the same state directory so the
dashboard can list and mint Pairing URLs without a second T3 process.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Callable

from sandbox.app_deploy._caddy import ensure_app_caddy_route
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.caddy_deploy import caddy_preflight
from sandbox.caddy_wildcard import _write_remote_b64, resolve_apps_base_domain
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.deployments._ghcr import (
    GhcrAuthorizationError,
    GhcrDispatchUnavailableError,
    GhcrRegistryError,
    resolve_or_build_stack_images,
)
from sandbox.deployments._workflow import WorkflowError, WorkflowTimeoutError
from sandbox.factory_reservations._remote import run_reserved
from sandbox.host_cleanup import cleanup_legacy_deployment_stack
from sandbox.infra_deploy import (
    VpsSshConfig,
    build_ssh_cmd,
    check_remote_docker,
    check_ssh_connection,
    resolve_vps_ssh_config,
)
from sandbox.source_transfer import stream_source_archive

DEFAULT_T3_HOST_REMOTE_DIR = "/opt/t3-host"
DEFAULT_T3_HOST_CONTAINER = "t3-host"
DEFAULT_T3_HOST_SUBDOMAIN = "t3"
DEFAULT_T3_HOST_UPSTREAM = "t3-host:3775"
T3_HOST_SOURCE_DIR = Path("sandboxes") / "t3-host"


def _emit(message: str, *, err: bool = False) -> None:
    print(message, file=sys.stderr if err else sys.stdout)


def _resolve_image(
    root: Path,
    env: dict[str, str],
    *,
    image: str | None,
    commit: str | None,
    ensure_images_fn: Callable[..., dict[str, str]] | None,
    log: Callable[[str], None],
) -> str:
    if image and image.strip():
        return image.strip()
    from sandbox._dashboard_env import resolve_dashboard_commit

    commit_label, full_commit = resolve_dashboard_commit(root, commit)
    resolved = resolve_or_build_stack_images(
        "dashboard",
        full_commit,
        env=env,
        ensure_images_fn=ensure_images_fn,
        log=log,
        fallback_commit=commit_label,
        enforce_pinned=True if full_commit is None else None,
    )
    value = (resolved.get("T3_HOST_IMAGE") or "").strip()
    if not value:
        raise ValueError(
            "Could not resolve the software-factory-t3-host image for this commit."
        )
    return value


def _sync_sources(config: VpsSshConfig, root: Path, log: Callable[[str], None]) -> bool:
    source = root / T3_HOST_SOURCE_DIR
    compose_file = source / "docker-compose.prod.yml"
    if not compose_file.is_file():
        log(f"❌ Missing {compose_file}")
        return False
    remote = (
        f"mkdir -p {shlex.quote(config.remote_dir)} && "
        f"tar -xzf - -C {shlex.quote(config.remote_dir)}"
    )
    try:
        stream_source_archive(
            ["tar", "-czf", "-", "-C", str(source), "docker-compose.prod.yml"],
            build_ssh_cmd(config, remote),
            timeout=120,
        )
        return True
    except (RuntimeError, OSError) as exc:
        log(f"❌ Factory Host T3 source sync failed: {exc}")
        return False


def deploy_t3_host(
    vps_config: VpsSshConfig,
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    base_domain: str | None = None,
    image: str | None = None,
    commit: str | None = None,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    timeout: int = 600,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Deploys or upgrades the Factory Host T3 Code Server and wires `t3.<APPS_BASE_DOMAIN>`."""
    log = log_cb or _emit
    root = factory_root or resolve_factory_root()
    env_map = dotenv if dotenv is not None else parse_env_file(root / ".env")
    env = {**env_map, **os.environ}
    resolved_base = resolve_apps_base_domain(base_domain, dotenv=env_map)
    public_url = f"https://{DEFAULT_T3_HOST_SUBDOMAIN}.{resolved_base}"
    config = replace(vps_config, remote_dir=DEFAULT_T3_HOST_REMOTE_DIR)

    if not check_ssh_connection(config):
        log(f"❌ SSH check failed for {config.user}@{config.host}:{config.port}.", err=True)
        return 1
    docker_ok, docker_msg = check_remote_docker(config)
    if not docker_ok:
        log(f"❌ {docker_msg}", err=True)
        return 1
    caddy_refusal = caddy_preflight(vps_config)
    if caddy_refusal:
        log(f"❌ {caddy_refusal}", err=True)
        return 1
    try:
        cleanup_legacy_deployment_stack(
            config, factory_root=root, dotenv=env_map,
            log_cb=lambda message: log(f"   ✓ {message}"),
        )
    except RuntimeError as exc:
        log(f"❌ {exc}", err=True)
        return 1

    resolved_image = _resolve_image(
        root,
        env,
        image=image,
        commit=commit,
        ensure_images_fn=ensure_images_fn,
        log=log,
    )
    if not _sync_sources(config, root, log):
        return 1

    compose_env = serialize_dotenv(
        {
            "APPS_BASE_DOMAIN": resolved_base,
            "T3_HOST_CONTAINER_NAME": DEFAULT_T3_HOST_CONTAINER,
            "T3_HOST_IMAGE": resolved_image,
            "T3_HOST_PUBLIC_URL": public_url,
        }
    )
    ok_env, env_msg = _write_remote_b64(
        config,
        f"{DEFAULT_T3_HOST_REMOTE_DIR}/.env",
        compose_env,
        mode="0600",
    )
    if not ok_env:
        log(f"❌ {env_msg}", err=True)
        return 1

    remote_script = (
        f"set -euo pipefail && cd {shlex.quote(DEFAULT_T3_HOST_REMOTE_DIR)} && "
        "mkdir -p state && chmod 700 state && "
        "docker network inspect dbhost-network >/dev/null 2>&1 || docker network create dbhost-network >/dev/null && "
        f"docker compose -p {DEFAULT_T3_HOST_CONTAINER} -f docker-compose.prod.yml pull && "
        f"docker compose -p {DEFAULT_T3_HOST_CONTAINER} -f docker-compose.prod.yml up -d --remove-orphans"
    )
    try:
        completed = subprocess.run(
            build_ssh_cmd(config, remote_script),
            timeout=timeout,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"❌ Factory Host T3 deployment could not run: {exc}", err=True)
        return 1
    if completed.returncode != 0:
        log(
            f"❌ Factory Host T3 deployment failed (exit {completed.returncode}).",
            err=True,
        )
        return completed.returncode

    ok_route, route_msg = ensure_app_caddy_route(
        vps_config,
        DEFAULT_T3_HOST_CONTAINER,
        f"{DEFAULT_T3_HOST_SUBDOMAIN}.{resolved_base}",
        DEFAULT_T3_HOST_UPSTREAM,
    )
    if not ok_route:
        log(f"❌ {route_msg}", err=True)
        return 1
    log(f"   ✓ {route_msg}")
    log(f"✅ Factory Host T3 Code Server deployed at {public_url}")
    log("   Redeploy the Factory Dashboard so the backend mounts the host state directory and serves its links.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra t3-host",
        description="Deploy the Factory Host's persistent T3 Code Server at t3.<APPS_BASE_DOMAIN>.",
    )
    parser.add_argument("--host")
    parser.add_argument("--user")
    parser.add_argument("--port", type=int)
    parser.add_argument("--key")
    parser.add_argument("--base-domain")
    parser.add_argument(
        "--commit",
        help="Pinned source commit to deploy (defaults to the current commit)",
    )
    parser.add_argument(
        "--image", help="Explicit software-factory-t3-host image reference"
    )
    args = parser.parse_args(argv)

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env")
    env = {**dotenv, **os.environ}
    try:
        config = resolve_vps_ssh_config(
            host=args.host,
            user=args.user,
            port=args.port,
            key_path=args.key,
            dotenv=env,
        )
        return run_reserved(
            "host",
            "Factory Host T3 Code Server deploy",
            lambda: deploy_t3_host(
                config,
                factory_root=root,
                dotenv=dotenv,
                base_domain=args.base_domain,
                image=args.image,
                commit=args.commit,
            ),
            config=config,
        )
    except (
        ValueError, FileNotFoundError, GhcrAuthorizationError, GhcrDispatchUnavailableError,
        GhcrRegistryError, WorkflowError, WorkflowTimeoutError,
    ) as exc:
        _emit(f"❌ {exc}", err=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
