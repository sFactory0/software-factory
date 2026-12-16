"""Shared remote deployment orchestration for the Factory Dashboard stacks."""

from __future__ import annotations

from pathlib import Path
import shlex
import subprocess
import sys
from typing import Callable

from sandbox._dashboard_env import (
    DASHBOARD_TARGET,
    DEFAULT_INTERNAL_CONTROL_PLANE_URL,
    DEFAULT_INTERNAL_DEPLOYMENT_BACKEND_URL,
    DEFAULT_LEGACY_STAGING_APP_SLUG,
    DEFAULT_LEGACY_STAGING_COMPOSE_PROJECT,
    DEFAULT_LEGACY_STAGING_CONTAINER,
    DEFAULT_LEGACY_STAGING_REMOTE_DIR,
    STAGING_TARGET,
    VpsWebStackTarget,
    _sync_dir_to_vps,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
    find_compose_source_dir as _find_compose_source_dir,
    resolve_stack_images,
    sync_backend_sources_to_vps,
)
from sandbox.app_deploy._caddy import remove_app_caddy_route
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.deployments._ghcr import ghcr_registry_env
from sandbox.caddy_deploy import caddy_preflight
from sandbox.caddy_wildcard import (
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
    with_testing_worker: bool = False,
    services: tuple[str, ...] = (),
    stream: bool = True,
    timeout: int = 600,
) -> tuple[int, str]:
    """Executes ./deploy.sh inside the remote VPS stack directory."""
    flags = ""
    if local_build:
        flags += " --local-build"
    if with_testing_worker:
        flags += " --with-testing-worker"
    for service in services:
        flags += f" --service {shlex.quote(service)}"
    remote_script = f"cd {shlex.quote(config.remote_dir)} && chmod +x deploy.sh && ./deploy.sh{flags}"
    cmd = build_ssh_cmd(config, remote_script)
    if stream:
        res = subprocess.run(cmd, check=False)
        return res.returncode, ""
    res = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True, check=False)
    return res.returncode, res.stdout + ("\n" + res.stderr if res.stderr else "")


def resolve_deploy_credentials(
    root: Path,
    env_map: dict[str, str],
    *,
    staging: bool,
) -> dict[str, str]:
    """Resolves dashboard Basic-auth credentials, preferring the Staging-specific pair."""
    base = resolve_web_ui_credentials(repo_root=root, env=env_map or None, enforce=False)
    if not staging:
        return resolve_web_ui_credentials(repo_root=root, env=env_map or None, enforce=True)
    username = (
        env_map.get("STAGING_WEB_UI_USERNAME")
        or base.get("WEB_UI_USERNAME", "")
    ).strip()
    password = (
        env_map.get("STAGING_WEB_UI_PASSWORD")
        or base.get("WEB_UI_PASSWORD", "")
    ).strip()
    if not username or not password:
        raise ValueError(
            "Missing Staging Factory Basic-auth credentials. Set STAGING_WEB_UI_USERNAME and "
            "STAGING_WEB_UI_PASSWORD (or WEB_UI_USERNAME and WEB_UI_PASSWORD) in .env."
        )
    return {"WEB_UI_USERNAME": username, "WEB_UI_PASSWORD": password}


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


def deploy_vps_nextjs_stack(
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
    with_testing_worker: bool = False,
    services: tuple[str, ...] = (),
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    after_wire_fn: Callable[[str, dict[str, str]], None] | None = None,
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

    refusal = caddy_preflight(vps_config)
    if refusal:
        _emit(f"❌ {refusal}", err=True)
        return 1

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
        creds = resolve_deploy_credentials(root, env_map, staging=target == STAGING_TARGET)
        resolved_cf = resolve_cloudflare_dns_token(None, dotenv=env_map)
        # The deployed Deployment Dashboard always reaches the private host service. A stale public or retired
        # Modal URL in .env must not be copied into the container.
        deployment_url = DEFAULT_INTERNAL_DEPLOYMENT_BACKEND_URL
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

    if local_build and target in (DASHBOARD_TARGET, STAGING_TARGET):
        if not sync_backend_sources_to_vps(target_cfg, root):
            return 1

    if target == STAGING_TARGET:
        remote_env = build_staging_remote_env(
            root,
            env_map,
            base_domain=resolved_base,
            username=creds["WEB_UI_USERNAME"],
            password=creds["WEB_UI_PASSWORD"],
            dashboard_commit=commit_label,
            full_commit=full_commit,
            image_vars=image_vars,
            local_build=local_build,
            with_testing_worker=with_testing_worker,
        )
    elif target == DASHBOARD_TARGET:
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
            dotenv=env_map,
        )
        remote_env["DEPLOYMENT_BACKEND_URL"] = deployment_url

    ok_env, msg_env = _write_remote_b64(
        target_cfg, f"{target_cfg.remote_dir}/.env", serialize_dotenv(remote_env), mode="0600",
    )
    if not ok_env:
        _emit(f"❌ {msg_env}", err=True)
        return 1

    if not local_build:
        from sandbox.release_channel import official_release_mode

        ghcr_env = {} if official_release_mode(env_map) else ghcr_registry_env(env_map)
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
    if with_testing_worker:
        exec_kwargs["with_testing_worker"] = True
    if services:
        exec_kwargs["services"] = services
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

    if after_wire_fn is not None:
        try:
            after_wire_fn(resolved_base, creds)
        except (RuntimeError, ValueError) as exc:
            _emit(f"❌ {exc}", err=True)
            return 1

    if target != STAGING_TARGET:
        cleanup_legacy_staging_dashboard(target_cfg, log_cb=lambda msg: _emit(msg))
    _emit(f"✅ {target.label} deployment complete!")
    return 0
