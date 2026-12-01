"""Remote deployment and Caddy ingress orchestration for Factory Dashboard and Deployment Dashboard."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Callable

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    DEFAULT_DASHBOARD_COMPOSE_PROJECT,
    DEFAULT_DASHBOARD_CONTAINER,
    DEFAULT_DASHBOARD_REMOTE_DIR,
    DEFAULT_DEPLOYER_APP_SLUG,
    DEFAULT_DEPLOYER_COMPOSE_PROJECT,
    DEFAULT_DEPLOYER_CONTAINER,
    DEFAULT_DEPLOYER_REMOTE_DIR,
    DEFAULT_DEPLOYER_SUBDOMAIN,
    DEFAULT_DEPLOYER_UPSTREAM,
    DEFAULT_FACTORY_BACKEND_CONTAINER,
    DEFAULT_INTERNAL_CONTROL_PLANE_URL,
    DEFAULT_LEGACY_STAGING_APP_SLUG,
    DEFAULT_LEGACY_STAGING_COMPOSE_PROJECT,
    DEFAULT_LEGACY_STAGING_CONTAINER,
    DEFAULT_LEGACY_STAGING_REMOTE_DIR,
    DEPLOYER_TARGET,
    VpsWebStackTarget,
    _sync_dir_to_vps,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    find_compose_source_dir as _find_compose_source_dir,
    resolve_stack_images,
    sync_backend_sources_to_vps,
)
from sandbox.deployments._ghcr import ghcr_registry_env
from sandbox.app_deploy._caddy import ensure_app_caddy_route, remove_app_caddy_route
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.caddy_deploy import setup_reverse_proxy
from sandbox.caddy_wildcard import (
    DEFAULT_DASHBOARD_WEB_UPSTREAM,
    DEFAULT_FACTORY_BACKEND_UPSTREAM,
    _write_remote_b64,
    resolve_apps_base_domain,
    resolve_cloudflare_dns_token,
    resolve_dashboard_upstream,
)
from sandbox.config import parse_env_file, resolve_factory_root, resolve_web_ui_credentials
from sandbox.infra_deploy import (
    VpsSshConfig,
    build_ssh_cmd,
    check_remote_docker,
    check_ssh_connection,
    resolve_vps_ssh_config,
)


def find_dashboard_source_dir(start_path: Path | None = None) -> Path:
    """Discovers the local dashboard directory containing deploy.sh and docker-compose.prod.yml."""
    return _find_compose_source_dir("dashboard", start_path)


def find_deployer_source_dir(start_path: Path | None = None) -> Path:
    """Discovers the local dashboard-deployer directory containing deploy.sh and docker-compose.prod.yml."""
    return _find_compose_source_dir("dashboard-deployer", start_path)


def sync_dashboard_to_vps(
    config: VpsSshConfig,
    source_dir: Path | None = None,
    timeout: int = 180,
) -> bool:
    """Synchronizes the local dashboard workspace to the VPS via tar over SSH."""
    return _sync_dir_to_vps(
        config,
        source_dir or find_dashboard_source_dir(),
        label="Dashboard",
        timeout=timeout,
    )


def sync_deployer_to_vps(
    config: VpsSshConfig,
    source_dir: Path | None = None,
    timeout: int = 180,
) -> bool:
    """Synchronizes the local dashboard-deployer workspace to the VPS via tar over SSH."""
    return _sync_dir_to_vps(
        config,
        source_dir or find_deployer_source_dir(),
        label="Deployment Dashboard",
        timeout=timeout,
    )


def execute_remote_dashboard_deploy(
    config: VpsSshConfig,
    *,
    local_build: bool = False,
    stream: bool = True,
    timeout: int = 600,
) -> tuple[int, str]:
    """Executes ./deploy.sh inside the remote VPS stack directory."""
    flag = " --local-build" if local_build else ""
    remote_script = f"cd {shlex.quote(config.remote_dir)} && chmod +x deploy.sh && ./deploy.sh{flag}"
    cmd = build_ssh_cmd(config, remote_script)
    if stream:
        res = subprocess.run(cmd, check=False)
        return res.returncode, ""
    res = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True, check=False)
    return res.returncode, res.stdout + ("\n" + res.stderr if res.stderr else "")


def cleanup_legacy_staging_dashboard(
    vps_config: VpsSshConfig,
    *,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Removes any retired sandbox-dashboard-staging container, directory, and Caddy route."""
    ok_route, route_msg = remove_app_caddy_route(vps_config, DEFAULT_LEGACY_STAGING_APP_SLUG)
    if ok_route and "already up to date" not in route_msg.lower() and log_cb:
        log_cb(f"   ✓ Removed legacy staging Caddy route ({DEFAULT_LEGACY_STAGING_APP_SLUG}.caddy)")

    cleanup_script = (
        f"if [ -d {shlex.quote(DEFAULT_LEGACY_STAGING_REMOTE_DIR)} ] || "
        f"docker inspect {shlex.quote(DEFAULT_LEGACY_STAGING_CONTAINER)} >/dev/null 2>&1; then "
        f"if [ -f {shlex.quote(DEFAULT_LEGACY_STAGING_REMOTE_DIR + '/docker-compose.prod.yml')} ]; then "
        f"docker compose -p {shlex.quote(DEFAULT_LEGACY_STAGING_COMPOSE_PROJECT)} "
        f"-f {shlex.quote(DEFAULT_LEGACY_STAGING_REMOTE_DIR + '/docker-compose.prod.yml')} down --remove-orphans >/dev/null 2>&1 || true; "
        "fi; "
        f"docker rm -f {shlex.quote(DEFAULT_LEGACY_STAGING_CONTAINER)} >/dev/null 2>&1 || true; "
        f"rm -rf {shlex.quote(DEFAULT_LEGACY_STAGING_REMOTE_DIR)}; "
        "echo REMOVED_STAGING; "
        "fi"
    )
    res = subprocess.run(
        build_ssh_cmd(vps_config, cleanup_script),
        timeout=60,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0 and "REMOVED_STAGING" in res.stdout and log_cb:
        log_cb(f"   ✓ Removed legacy staging stack ({DEFAULT_LEGACY_STAGING_REMOTE_DIR})")


def _deploy_vps_nextjs_stack(
    vps_config: VpsSshConfig,
    target: VpsWebStackTarget,
    *,
    stack_key: str,
    sync_fn: Callable[[VpsSshConfig, Path], bool],
    find_source_fn: Callable[[Path | None], Path],
    wire_caddy_fn: Callable[[VpsSshConfig, str, str, str, dict[str, str], Path], tuple[bool, str]],
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    control_plane_url: str | None = None,
    dashboard_commit: str | None = None,
    local_build: bool = False,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Shared orchestration for syncing, GHCR pull or --local-build, env sync, and Caddy convergence."""
    def _emit(msg: str, *, err: bool = False) -> None:
        if log_cb:
            log_cb(msg)
        print(msg, file=sys.stderr if err else sys.stdout)

    target_cfg = VpsSshConfig(
        host=vps_config.host,
        user=vps_config.user,
        port=vps_config.port,
        key_path=vps_config.key_path,
        remote_dir=target.remote_dir,
    )
    root = factory_root or resolve_factory_root()
    env_map = dotenv if dotenv is not None else (parse_env_file(root / ".env") if (root / ".env").is_file() else {})

    try:
        resolved_base = resolve_apps_base_domain(None, dotenv=env_map)
        caddy_backend_upstream, lookup_err = resolve_dashboard_upstream(
            None if target == DASHBOARD_TARGET else control_plane_url,
            base_domain=resolved_base,
            dotenv=env_map,
            repo_root=root,
        )
        if not caddy_backend_upstream:
            raise ValueError(lookup_err or "Could not resolve Factory Backend upstream.")
        bff_origin = (control_plane_url or "").strip().rstrip("/") or DEFAULT_INTERNAL_CONTROL_PLANE_URL
        creds = resolve_web_ui_credentials(repo_root=root, env=env_map or None, enforce=True)
        resolved_cf = resolve_cloudflare_dns_token(None, dotenv=env_map)
        deployment_url = (
            env_map.get("DEPLOYMENT_BACKEND_URL") or os.environ.get("DEPLOYMENT_BACKEND_URL") or "http://deployment-backend-api:8000"
        ).strip().rstrip("/")
        if target == DEPLOYER_TARGET and not deployment_url:
            raise ValueError("DEPLOYMENT_BACKEND_URL is required; deploy Deployment Backend first.")
        commit_label, full_commit, image_vars = resolve_stack_images(
            stack_key,
            root,
            env_map,
            dashboard_commit,
            local_build=local_build,
            ensure_images_fn=ensure_images_fn,
            log=_emit,
        )
    except (ValueError, RuntimeError) as exc:
        _emit(f"❌ {exc}", err=True)
        return 1

    _emit(f"🚀 Deploying {target.label} to {target_cfg.user}@{target_cfg.host}:{target_cfg.remote_dir}")
    if not check_ssh_connection(target_cfg):
        _emit(f"❌ Cannot connect via SSH to {target_cfg.user}@{target_cfg.host}:{target_cfg.port}.", err=True)
        return 1
    docker_ok, docker_msg = check_remote_docker(target_cfg)
    if not docker_ok:
        _emit(f"❌ {docker_msg}", err=True)
        return 1

    source_dir = find_source_fn(root)
    if not sync_fn(target_cfg, source_dir):
        return 1

    if local_build and target == DASHBOARD_TARGET:
        if not sync_backend_sources_to_vps(target_cfg, root):
            return 1

    if target == DASHBOARD_TARGET:
        remote_env = build_factory_backend_remote_env(
            root,
            env_map,
            base_domain=resolved_base,
            control_plane_url=bff_origin,
            username=creds["WEB_UI_USERNAME"],
            password=creds["WEB_UI_PASSWORD"],
            dashboard_commit=commit_label,
            full_commit=full_commit,
            image_vars=image_vars,
        )
    else:
        remote_env = build_dashboard_remote_env(
            control_plane_url=bff_origin,
            username=creds["WEB_UI_USERNAME"],
            password=creds["WEB_UI_PASSWORD"],
            base_domain=resolved_base,
            container_name=target.container_name,
            compose_project=target.compose_project,
            dashboard_commit=commit_label,
            extra_images=image_vars,
        )
        remote_env["DEPLOYMENT_BACKEND_URL"] = deployment_url

    ok_env, msg_env = _write_remote_b64(
        target_cfg, f"{target_cfg.remote_dir}/.env", serialize_dotenv(remote_env), mode="0600",
    )
    if not ok_env:
        _emit(f"❌ {msg_env}", err=True)
        return 1

    if not local_build:
        ghcr_env = ghcr_registry_env(env_map)
        if ghcr_env:
            ok_ghcr, msg_ghcr = _write_remote_b64(
                target_cfg, f"{target_cfg.remote_dir}/.ghcr.env", serialize_dotenv(ghcr_env), mode="0600",
            )
            if not ok_ghcr:
                _emit(f"❌ {msg_ghcr}", err=True)
                return 1

    exec_kwargs: dict[str, object] = {"stream": stream}
    if local_build:
        exec_kwargs["local_build"] = True
    code, out = execute_remote_dashboard_deploy(target_cfg, **exec_kwargs)
    if code != 0:
        _emit(f"❌ Remote {target.label} start failed (exit {code}).", err=True)
        if out:
            _emit(out, err=True)
        return code

    caddy_upstream = control_plane_url.strip().rstrip("/") if control_plane_url and target == DASHBOARD_TARGET else caddy_backend_upstream
    ok_route, route_msg = wire_caddy_fn(
        target_cfg, resolved_base, caddy_upstream, resolved_cf, env_map, root,
    )
    if not ok_route:
        _emit(f"❌ {route_msg}", err=True)
        return 1
    _emit(f"   ✓ {route_msg}")

    cleanup_legacy_staging_dashboard(target_cfg, log_cb=lambda msg: _emit(msg))
    _emit(f"✅ {target.label} deployment complete!")
    return 0


def deploy_dashboard(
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
    """Deploys Factory Backend + Factory Dashboard to /opt/sandbox-dashboard and wires apex Caddy routing."""
    def _wire_apex(
        target_cfg: VpsSshConfig,
        resolved_base: str,
        upstream: str,
        resolved_cf: str,
        env_map: dict[str, str],
        root: Path,
    ) -> tuple[bool, str]:
        ok, msg = setup_reverse_proxy(
            vps_config=target_cfg,
            wildcard=True,
            base_domain=resolved_base,
            cf_dns_token=resolved_cf,
            dashboard=True,
            dashboard_upstream=upstream,
            dashboard_web_upstream=DASHBOARD_TARGET.upstream,
            dotenv=env_map,
            env_file_path=root / ".env",
            source_dir=root / "resource-plane" / "caddy",
        )
        return (ok, msg if ok else f"Apex routing failed: {msg}")

    return _deploy_vps_nextjs_stack(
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
        return (ok, f"Deployment Dashboard live at https://{fqdn} ({msg})" if ok else msg)

    return _deploy_vps_nextjs_stack(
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
    return runner(vps_cfg, **kwargs)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deploying the Factory Dashboard to the VPS."""
    return _run_stack_cli(build_dashboard_deploy_parser(), DASHBOARD_TARGET, deploy_dashboard, argv)


def deployer_main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deploying the Deployment Dashboard to the VPS."""
    return _run_stack_cli(build_deployer_deploy_parser(), DEPLOYER_TARGET, deploy_deployer, argv)


if __name__ == "__main__":
    sys.exit(main())
