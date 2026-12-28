"""Deploy, verify, and tear down the isolated Preview Factory stack (ADR 0184, ADR 0212)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
import shlex
import subprocess
import time
from typing import Any

import httpx

from sandbox._dashboard_env import (
    DEFAULT_STAGING_APP_SLUG,
    DEFAULT_STAGING_COMPOSE_PROJECT,
    DEFAULT_STAGING_CONTAINER,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
    PREVIEW_DASHBOARD_ORIGIN,
    STAGING_TARGET,
    emit_log,
    resolve_dashboard_commit,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route, remove_app_caddy_route
from sandbox.backend_addresses import DEFAULT_STAGING_BACKEND_CONTAINER, staging_backend_origin
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.dashboard_stack_deploy import (
    deploy_vps_nextjs_stack,
    find_dashboard_source_dir,
    resolve_deploy_credentials,
    sync_dashboard_to_vps,
)
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd
from sandbox.preview_release import (
    HostPreviewPlatform,
    PreviewPlatform,
    failed_deployment_state,
    retire_preview_web,
    staging_route_snippet,
    verify_preview_backend,
)

# The only service the Preview backend deploy starts; factory-staging-web is retired.
DEFAULT_STAGING_BACKEND_SERVICE = "factory-staging-backend"


def _pinned_commit(root: Path, env_map: Mapping[str, str], requested: str | None) -> str:
    """Resolves one full 40-character commit for the Preview Vercel release and host deploy."""
    clean = (requested or "").strip()
    if clean:
        if len(clean) == 40:
            return clean
        return resolve_dashboard_commit(root, clean)[1] or ""
    from sandbox.release_channel import official_release_mode, release_channel, resolve_release_for_deployment

    if official_release_mode(env_map):
        release = resolve_release_for_deployment(env_map, commit=None, channel=release_channel(dict(env_map)))
        return release.manifest.commit
    return resolve_dashboard_commit(root, None)[1] or ""


def deploy_staging(
    vps_config: VpsSshConfig,
    *,
    factory_root: Path | None = None,
    dotenv: dict[str, str] | None = None,
    dashboard_commit: str | None = None,
    local_build: bool = False,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
    preview_fn: Callable[[Mapping[str, str], str], PreviewPlatform] = HostPreviewPlatform,
    revision_fn: Callable[[], str] | None = None,
    retire_fn: Callable[[VpsSshConfig, str], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval: float = 5.0,
    ready_timeout: float = 900.0,
    verify_timeout: float = 300.0,
) -> int:
    """Deploys the Preview backend and its Vercel Preview release, alias, verification, and web retirement."""
    _emit = partial(emit_log, log_cb=log_cb)
    root = factory_root or resolve_factory_root()
    env_map = dotenv if dotenv is not None else (
        parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    )
    try:
        resolved_base = resolve_apps_base_domain(None, dotenv=env_map)
        creds = resolve_deploy_credentials(root, env_map, staging=True)
        commit = _pinned_commit(root, env_map, dashboard_commit)
        if len(commit) != 40:
            raise ValueError(
                "Deploy Preview Factory needs a full 40-character commit; pass --commit <sha> or commit your checkout."
            )
        preview_values = {
            **env_map,
            **creds,
            "STAGING_WEB_UI_USERNAME": creds["WEB_UI_USERNAME"],
            "STAGING_WEB_UI_PASSWORD": creds["WEB_UI_PASSWORD"],
            "APPS_BASE_DOMAIN": resolved_base,
        }
        platform = preview_fn(preview_values, resolved_base)
    except (ValueError, RuntimeError) as exc:
        _emit(f"❌ {exc}", err=True)
        return 1

    def _wire_staging(
        target_cfg: VpsSshConfig,
        resolved_base_arg: str,
        upstream: str,
        resolved_cf: str,
        _env_map: dict[str, str],
        _root: Path,
    ) -> tuple[bool, str]:
        fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{resolved_base_arg}"
        # The Preview browser is the Vercel Preview environment; its host route redirects there and keeps the
        # Preview API host in the same managed snippet (ADR 0212, decision 7).
        content = staging_route_snippet(fqdn, upstream, resolved_base_arg, web_upstream=None)
        ok, msg = ensure_app_caddy_route(
            target_cfg,
            DEFAULT_STAGING_APP_SLUG,
            fqdn,
            upstream,
            base_domain=resolved_base_arg,
            cf_dns_token=resolved_cf,
            dashboard_upstream=upstream,
            route_content=content,
            # Staging must never take over apex routing by bootstrapping the wildcard site.
            bootstrap_wildcard=False,
        )
        return (ok, f"Staging Factory route active at https://{fqdn} ({msg})" if ok else msg)

    def _verify_backend(resolved_base_arg: str, creds_arg: dict[str, str]) -> None:
        verify_preview_backend(
            resolved_base_arg,
            creds_arg["WEB_UI_USERNAME"],
            creds_arg["WEB_UI_PASSWORD"],
            log_cb=log_cb,
        )

    code = deploy_vps_nextjs_stack(
        vps_config,
        STAGING_TARGET,
        stack_key="dashboard",
        sync_fn=sync_dashboard_to_vps,
        find_source_fn=find_dashboard_source_dir,
        wire_caddy_fn=_wire_staging,
        factory_root=factory_root,
        dotenv=env_map,
        control_plane_url=staging_backend_origin(env_map),
        dashboard_commit=commit,
        local_build=local_build,
        ensure_images_fn=ensure_images_fn,
        services=(DEFAULT_STAGING_BACKEND_SERVICE,),
        after_wire_fn=_verify_backend,
        stream=stream,
        log_cb=log_cb,
    )
    if code != 0:
        return code

    try:
        _release_preview(
            platform, commit, resolved_base, log_cb,
            revision_fn=revision_fn or staging_revision,
            clock=clock, sleep=sleep, poll_interval=poll_interval,
            ready_timeout=ready_timeout, verify_timeout=verify_timeout,
        )
        (retire_fn or partial(retire_preview_web, backend_origin=staging_backend_origin(env_map)))(
            vps_config, resolved_base,
        )
    except (RuntimeError, ValueError) as exc:
        _emit(f"❌ Preview Factory release failed: {exc}", err=True)
        return 1
    _emit(f"✅ Preview Factory deployed at {PREVIEW_DASHBOARD_ORIGIN} for {commit[:7]}")
    return 0


def _release_preview(
    platform: PreviewPlatform,
    commit: str,
    base_domain: str,
    log_cb: Callable[[str], None] | None,
    *,
    revision_fn: Callable[[], str],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    poll_interval: float,
    ready_timeout: float,
    verify_timeout: float,
) -> None:
    def log(message: str) -> None:
        if log_cb:
            log_cb(message)
        else:
            print(message)

    release = platform.release(commit)
    log(f"Vercel Preview deployment {release.deployment_id} submitted for {commit[:7]}.")
    state = (release.state or "QUEUED").upper()
    deadline = clock() + ready_timeout
    while state != "READY":
        if failed_deployment_state(state):
            raise RuntimeError(f"Vercel Preview deployment {release.deployment_id} ended {state}.")
        if clock() >= deadline:
            raise RuntimeError(f"Vercel Preview deployment {release.deployment_id} did not become READY ({state}).")
        sleep(poll_interval)
        state = platform.deployment_state(release.deployment_id).upper()
    log(f"✓ Vercel Preview deployment {release.deployment_id} is READY.")
    if not release.url:
        raise RuntimeError("Vercel did not report the Preview deployment URL; no alias was set.")
    result = platform.alias(release.url)
    if result.state != "aliased":
        detail = f": {result.detail}" if result.detail else ""
        raise RuntimeError(f"Vercel alias {result.alias} is {result.state}{detail}.")
    log(f"✓ Vercel alias {result.alias} set.")
    deadline = clock() + verify_timeout
    last_error = ""
    while True:
        try:
            live = revision_fn()
            if live == commit:
                log(f"✓ {PREVIEW_DASHBOARD_ORIGIN} serves {commit[:7]}.")
                return
            last_error = f"{PREVIEW_DASHBOARD_ORIGIN} reports {live or 'no commit'}, expected {commit[:7]}"
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            last_error = str(exc)
        if clock() >= deadline:
            raise RuntimeError(f"Preview origin did not serve {commit[:7]}: {last_error}")
        sleep(poll_interval)


def read_staging_health(*, timeout: float = 15.0) -> dict[str, Any]:
    """The public /api/health of the Preview Factory, served by Vercel. Raises when it cannot be read."""
    response = httpx.get(f"{PREVIEW_DASHBOARD_ORIGIN}/api/health", timeout=timeout, follow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


def staging_revision() -> str:
    """The commit the Preview Factory reports, after confirming its role. Empty when it reports none."""
    try:
        payload = read_staging_health()
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(f"Preview Factory health could not be read: {exc}") from exc
    if payload.get("instance_role") != "staging":
        raise RuntimeError(f"Preview health reported instance_role={payload.get('instance_role')!r}.")
    revision = payload.get("dashboard_commit")
    return revision if isinstance(revision, str) else ""


def teardown_staging(
    vps_config: VpsSshConfig,
    *,
    purge_data: bool = False,
    stream: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> int:
    """Stops the Preview Factory stack and removes its Caddy route, preserving data unless asked."""
    _emit = partial(emit_log, log_cb=log_cb)
    remote = shlex.quote(DEFAULT_STAGING_REMOTE_DIR)
    compose_file = shlex.quote(f"{DEFAULT_STAGING_REMOTE_DIR}/docker-compose.stack.yml")
    containers = " ".join(
        shlex.quote(name)
        for name in (
            "factory-staging-web",
            DEFAULT_STAGING_BACKEND_CONTAINER,
        )
    )
    script = (
        f"if [ -f {compose_file} ]; then "
        f"cd {remote} && docker compose -p {shlex.quote(DEFAULT_STAGING_COMPOSE_PROJECT)} "
        f"-f {shlex.quote('docker-compose.stack.yml')} down --remove-orphans "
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
    res = subprocess.run(build_ssh_cmd(target_cfg, script), check=False, capture_output=not stream, text=True)
    if res.returncode != 0:
        output = (res.stderr or res.stdout or "").strip()
        _emit(f"❌ Staging Factory teardown failed (exit {res.returncode}).", err=True)
        if output:
            _emit(output, err=True)
        return res.returncode
    ok_route, route_msg = remove_app_caddy_route(vps_config, DEFAULT_STAGING_APP_SLUG)
    if not ok_route:
        _emit(f"❌ Could not remove Preview Factory Caddy route: {route_msg}", err=True)
        return 1
    _emit("   ✓ Removed Preview Factory Caddy route")
    _emit(
        "✅ Preview Factory stopped. Data retained under "
        f"{DEFAULT_STAGING_REMOTE_DIR}/.data."
        if not purge_data
        else "✅ Preview Factory stopped and its state purged."
    )
    return 0
