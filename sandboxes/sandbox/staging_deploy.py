"""Deploy, verify, and tear down the isolated Staging Factory stack (ADR 0184)."""

from __future__ import annotations

from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Literal
import uuid

import httpx
from pydantic import BaseModel, Field

from sandbox import host_ssh
from sandbox._deploy_state import utc_now_iso
from sandbox._dashboard_env import (
    DEFAULT_STAGING_APP_SLUG,
    DEFAULT_STAGING_BACKEND_CONTAINER,
    DEFAULT_STAGING_COMPOSE_PROJECT,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
    STAGING_TARGET,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route, remove_app_caddy_route
from sandbox.caddy_wildcard import render_dashboard_split_route, resolve_apps_base_domain
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.deployments._artifact_resolution import build_stack_plan, prepare_deployment_artifacts
from sandbox.deployments._configuration import configuration
from sandbox.deployments._progress import ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider
from sandbox.deployments._source import checkout, validate_commit
from sandbox.infra_deploy import (
    VpsSshConfig,
    build_ssh_cmd,
    check_remote_docker,
    check_ssh_connection,
    resolve_vps_ssh_config,
)
from sandbox.resources_deploy import redact_deploy_log_line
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


# --- Deployment Backend job kind `staging` (ADR 0212) -------------------------------------------------------------

StagingDeployStatus = Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"]


class StagingDeployRecord(BaseModel):
    """Durable state record for a Deployment-Backend-triggered Staging Factory deploy."""

    deploy_id: str
    status: StagingDeployStatus = "queued"
    current_label: str = "Queued Staging Factory deployment"
    target_url: str | None = None
    commit: str | None = None
    commit_short: str | None = None
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    config_secret: str | None = None
    recovery_required: bool = False
    recovery_command: str | None = None
    waiting_checkpoint: WaitingCheckpoint | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    with_testing_worker: bool = False


class StagingDeployStatusResponse(BaseModel):
    """Response returned by GET /api/staging/deploy."""

    deploy: StagingDeployRecord | None = None


def read_staging_health(base_domain: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """The public /api/health of the Staging Factory. Raises when it cannot be read."""
    response = httpx.get(
        f"https://{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}/api/health", timeout=timeout, follow_redirects=False,
    )
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


def staging_revision(base_domain: str) -> str:
    """The commit the Staging Factory reports, after confirming its role. Empty when it reports none."""
    try:
        payload = read_staging_health(base_domain)
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(f"Staging Factory health could not be read: {exc}") from exc
    if payload.get("instance_role") != "staging":
        raise RuntimeError(f"Staging health reported instance_role={payload.get('instance_role')!r}.")
    revision = payload.get("dashboard_commit")
    return revision if isinstance(revision, str) else ""


def execute_staging_deploy(
    deploy_id: str,
    store: Any,
    *,
    config_fn: Callable[[], dict[str, str]] = configuration,
    checkout_fn: Callable[[Path, str, dict[str, str]], Path] = checkout,
    ssh_check_fn: Callable[[VpsSshConfig], bool] = check_ssh_connection,
    docker_check_fn: Callable[[VpsSshConfig], tuple[bool, str]] = check_remote_docker,
    deploy_fn: Callable[..., int] = deploy_staging,
    revision_fn: Callable[[str], str] = staging_revision,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
) -> StagingDeployRecord:
    """Runs one queued Staging Factory job through `deploy_staging()`, the path `infra dashboard --staging` uses."""
    jobs = store.jobs("staging")
    if not jobs.claim(deploy_id, uuid.uuid4().hex):
        return jobs.get(deploy_id)
    record = jobs.get(deploy_id)
    secret_values: list[str] = []
    pre_resolution: dict[str, Any] | None = None

    def update(**fields: Any) -> StagingDeployRecord:
        nonlocal record
        record = jobs.update(deploy_id, **fields)
        return record

    def log(message: str) -> None:
        update(append_logs=[redact_deploy_log_line(message, secret_values)])

    try:
        from sandbox.release_channel import official_release_mode

        values = config_fn()
        secret_values = [v for v in values.values() if isinstance(v, str) and len(v) >= 8]
        required = (
            "WEB_UI_USERNAME", "WEB_UI_PASSWORD", host_ssh.HOST, host_ssh.PRIVATE_KEY,
            "APPS_BASE_DOMAIN",
        )
        if not official_release_mode(values):
            required = ("GH_TOKEN", "GH_ORG_NAME", *required)
        missing = [key for key in required if not host_ssh.setting(values, key).strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))

        validate_commit(record.commit)
        raw_checkpoint = getattr(record, "waiting_checkpoint", None)
        if raw_checkpoint is not None:
            checkpoint = WaitingCheckpoint.model_validate(raw_checkpoint)
            if checkpoint.refresh_requested_at:
                if checkpoint.wait_kind != "build" or not checkpoint.plan:
                    raise RuntimeError("Staging Factory supports only a saved build waiting checkpoint.")
                update(status="building", current_label="Refreshing build status")
                pre_resolution = prepare_deployment_artifacts(
                    checkpoint.plan, kind="staging", stack=checkpoint.stack or "dashboard",
                    gh_token=values["GH_TOKEN"], env=values, log=log, checkpoint=checkpoint,
                )
                update(waiting_checkpoint=None)
                log("Using artifacts verified by the explicit Refresh build status action.")
        domain = resolve_apps_base_domain(values["APPS_BASE_DOMAIN"], dotenv=values)
        target_url = f"https://{DEFAULT_STAGING_SUBDOMAIN}.{domain}"
        update(status="cloning", target_url=target_url, current_label=f"Checking out {record.commit_short}")

        with tempfile.TemporaryDirectory(prefix="staging-deploy-") as tmp_dir:
            root = Path(tmp_dir)
            source = checkout_fn(root / "release", record.commit, values)
            log(f"Checked out {record.commit_short} ({record.commit}).")

            ensure_headless_ssh_config()
            key_file = root / "vps-key"
            key_file.write_text(host_ssh.setting(values, host_ssh.PRIVATE_KEY).rstrip() + "\n", encoding="utf-8")
            key_file.chmod(0o600)
            raw_port = host_ssh.setting(values, host_ssh.PORT).strip()
            vps_config = resolve_vps_ssh_config(
                host=host_ssh.setting(values, host_ssh.HOST),
                user=host_ssh.setting(values, host_ssh.USER).strip() or None,
                port=int(raw_port) if raw_port else None,
                key_path=key_file,
                dotenv=values,
            )
            if not ssh_check_fn(vps_config):
                raise RuntimeError(f"Cannot connect via SSH to {vps_config.user}@{vps_config.host}:{vps_config.port}.")
            docker_ok, docker_msg = docker_check_fn(vps_config)
            if not docker_ok:
                raise RuntimeError(docker_msg)

            def _ensure_images(stack: str, target_sha: str | None = None, **kwargs) -> dict[str, str]:
                if pre_resolution is not None:
                    return dict(pre_resolution["image_vars"])
                if ensure_images_fn is not None:
                    return ensure_images_fn(stack, target_sha, **kwargs)
                plan = build_stack_plan(stack, target_sha or record.commit, env=values)
                resolution = prepare_deployment_artifacts(
                    plan, kind="staging", stack=stack, gh_token=values["GH_TOKEN"],
                    env=values, log=log,
                )
                return dict(resolution["image_vars"])

            update(status="deploying", current_label=f"Deploying Staging Factory ({record.commit_short})")
            code = deploy_fn(
                vps_config,
                factory_root=source,
                dotenv=values,
                dashboard_commit=record.commit,
                with_testing_worker=record.with_testing_worker,
                ensure_images_fn=_ensure_images,
                stream=False,
                log_cb=log,
            )
            if code != 0:
                raise RuntimeError(f"Staging Factory deploy failed with exit code {code}.")

            live = revision_fn(domain)
            if live != record.commit:
                raise RuntimeError(f"Staging Factory reports {live or 'no commit'}; expected {record.commit}.")
            log(f"✅ Staging Factory live at {target_url} ({record.commit_short}).")
            return update(status="ready", target_url=target_url, current_label=f"Live at {target_url}",
                          waiting_checkpoint=None, error=None)
    except WaitingForProvider as waiting:
        cp = waiting.checkpoint
        log(waiting.message)
        return update(
            status="waiting",
            current_label=f"Waiting for GitHub image build ({cp.commit[:7]}) — Refresh build status",
            waiting_checkpoint=cp, error=None,
        )
    except ProviderWaitFailed as failed:
        log(str(failed))
        return update(
            status="failed", current_label="Deployment failed",
            waiting_checkpoint=failed.checkpoint, error=str(failed),
            append_logs=[f"❌ {failed}"],
        )
    except Exception as exc:
        err_msg = redact_deploy_log_line(str(exc), secret_values)
        return update(
            status="failed",
            current_label="Deployment failed",
            error=err_msg,
            append_logs=[f"❌ {err_msg}"],
        )
