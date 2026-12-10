"""Deploy, verify, and tear down the isolated Staging Factory stack (ADR 0184)."""

from __future__ import annotations

from pathlib import Path
import shlex
import subprocess
import sys
import time
from typing import Callable

from sandbox._dashboard_env import (
    DEFAULT_STAGING_APP_SLUG,
    DEFAULT_STAGING_BACKEND_CONTAINER,
    DEFAULT_STAGING_COMPOSE_PROJECT,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
    STAGING_TARGET,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route, remove_app_caddy_route
from sandbox.caddy_wildcard import render_dashboard_split_route
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd
from sandbox.dashboard_stack_deploy import (
    deploy_vps_nextjs_stack,
    find_dashboard_source_dir,
    sync_dashboard_to_vps,
)


def verify_staging_public(
    base_domain: str,
    username: str,
    password: str,
    *,
    timeout: int = 120,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Waits for the public Staging Factory to report its role and route usage traffic to its backend."""
    import httpx

    from sandbox.deployments._usage_canary import UsageIngressError, verify_public_usage

    origin = f"https://{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}"
    auth = (username, password)
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            health = httpx.get(f"{origin}/api/health", timeout=10, follow_redirects=False)
            health.raise_for_status()
            payload = health.json()
            if payload.get("instance_role") != "staging":
                raise RuntimeError(
                    f"Staging health reported instance_role={payload.get('instance_role')!r}."
                )
            backend = httpx.get(f"{origin}/health", auth=auth, timeout=10, follow_redirects=False)
            backend.raise_for_status()
            verify_public_usage(origin, auth, timeout=15)
            if log_cb:
                log_cb(f"   ✓ Staging health and /api/t3-usage/* routing verified at {origin}")
            return
        except (httpx.HTTPError, ValueError, RuntimeError, UsageIngressError) as exc:
            last_error = str(exc)
            time.sleep(3)
    raise RuntimeError(f"Staging Factory did not become healthy at {origin}: {last_error}")


def deploy_staging(
    vps_config: VpsSshConfig,
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    dashboard_commit: str | None = None,
    local_build: bool = False,
    with_testing_worker: bool = False,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Deploys an isolated Staging Factory to /opt/factory-staging at staging.<APPS_BASE_DOMAIN>."""

    def _wire_staging(
        target_cfg: VpsSshConfig,
        resolved_base: str,
        upstream: str,
        resolved_cf: str,
        _env_map: dict[str, str],
        _root: Path,
    ) -> tuple[bool, str]:
        fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{resolved_base}"
        content = render_dashboard_split_route(fqdn, upstream, STAGING_TARGET.upstream)
        ok, msg = ensure_app_caddy_route(
            target_cfg,
            DEFAULT_STAGING_APP_SLUG,
            fqdn,
            upstream,
            base_domain=resolved_base,
            cf_dns_token=resolved_cf,
            dashboard_upstream=upstream,
            apex_cli_only=True,
            route_content=content,
            # Staging must never take over apex routing by bootstrapping the wildcard site.
            bootstrap_wildcard=False,
        )
        return (ok, f"Staging Factory live at https://{fqdn} ({msg})" if ok else msg)

    def _verify(resolved_base: str, creds: dict[str, str]) -> None:
        verify_staging_public(
            resolved_base,
            creds["WEB_UI_USERNAME"],
            creds["WEB_UI_PASSWORD"],
            log_cb=log_cb,
        )

    return deploy_vps_nextjs_stack(
        vps_config,
        STAGING_TARGET,
        stack_key="dashboard",
        sync_fn=sync_dashboard_to_vps,
        find_source_fn=find_dashboard_source_dir,
        wire_caddy_fn=_wire_staging,
        factory_root=factory_root,
        dotenv=dotenv,
        control_plane_url=f"http://{DEFAULT_STAGING_BACKEND_CONTAINER}:8000",
        dashboard_commit=dashboard_commit,
        local_build=local_build,
        with_testing_worker=with_testing_worker,
        ensure_images_fn=ensure_images_fn,
        after_wire_fn=_verify,
        stream=stream,
        log_cb=log_cb,
    )


def teardown_staging(
    vps_config: VpsSshConfig,
    *,
    purge_data: bool = False,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Stops the Staging Factory stack and removes its Caddy route, preserving data unless asked."""
    def _emit(msg: str, *, err: bool = False) -> None:
        if log_cb:
            log_cb(msg)
        print(msg, file=sys.stderr if err else sys.stdout)

    remote = shlex.quote(DEFAULT_STAGING_REMOTE_DIR)
    compose_file = shlex.quote(f"{DEFAULT_STAGING_REMOTE_DIR}/docker-compose.staging.yml")
    containers = " ".join(
        shlex.quote(name)
        for name in (
            "factory-staging-web",
            "factory-staging-backend",
            "factory-staging-automation-worker",
            "factory-staging-testing-worker",
        )
    )
    script = (
        f"if [ -f {compose_file} ]; then "
        f"cd {remote} && docker compose -p {shlex.quote(DEFAULT_STAGING_COMPOSE_PROJECT)} "
        f"-f {shlex.quote('docker-compose.staging.yml')} --profile testing down --remove-orphans "
        ">/dev/null 2>&1 || true; fi; "
        f"docker rm -f {containers} >/dev/null 2>&1 || true; "
    )
    if purge_data:
        script += (
            f"rm -rf {remote}/.data {remote}/.testing-state {remote}/.t3-host {remote}/.backend-src; "
        )
    script += (
        "ids=$(docker ps -aq --filter label=software-factory.instance=staging); "
        "[ -z \"$ids\" ] || docker rm -f $ids >/dev/null 2>&1 || true; "
        "docker network rm factory-staging-private >/dev/null 2>&1 || true; "
        "echo STAGING_DOWN"
    )

    target_cfg = VpsSshConfig(
        host=vps_config.host,
        user=vps_config.user,
        port=vps_config.port,
        key_path=vps_config.key_path,
        remote_dir=DEFAULT_STAGING_REMOTE_DIR,
    )
    cmd = build_ssh_cmd(target_cfg, script)
    res = subprocess.run(cmd, check=False, capture_output=not stream, text=True)
    if res.returncode != 0:
        output = (res.stderr or res.stdout or "").strip()
        _emit(f"❌ Staging Factory teardown failed (exit {res.returncode}).", err=True)
        if output:
            _emit(output, err=True)
        return res.returncode

    ok_route, route_msg = remove_app_caddy_route(vps_config, DEFAULT_STAGING_APP_SLUG)
    if not ok_route:
        _emit(f"❌ Could not remove Staging Factory Caddy route: {route_msg}", err=True)
        return 1
    _emit("   ✓ Removed Staging Factory Caddy route")
    _emit(
        "✅ Staging Factory stopped. Data retained under "
        f"{DEFAULT_STAGING_REMOTE_DIR}/.data."
        if not purge_data
        else "✅ Staging Factory stopped and its state purged."
    )
    return 0
