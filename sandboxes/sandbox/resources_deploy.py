"""Single-unit Deployment Backend execution and routes for Resources Dashboard."""

from __future__ import annotations

from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
from typing import Any, Callable, Literal, Sequence
import uuid

import httpx
from pydantic import BaseModel, Field

from sandbox import host_ssh
from sandbox._deploy_state import utc_now_iso
from sandbox.app_deploy._caddy import ensure_app_caddy_route
from sandbox.caddy_wildcard import (
    DEFAULT_WEB_UPSTREAM,
    resolve_apps_base_domain,
    resolve_cloudflare_dns_token,
)
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.deployments._artifact_resolution import build_stack_plan, prepare_deployment_artifacts
from sandbox.deployments._configuration import configuration
from sandbox.deployments._ghcr import ensure_stack_images, ghcr_registry_env
from sandbox.deployments._progress import ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider
from sandbox.deployments._source import checkout, validate_commit
from sandbox.infra_deploy import (
    VpsSshConfig,
    build_ssh_cmd,
    check_remote_docker,
    check_ssh_connection,
    execute_remote_deploy,
    resolve_vps_ssh_config,
    sync_resource_plane_to_vps,
)

ResourcesDeployStatus = Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"]

_SENSITIVE_BANNER_RE = re.compile(
    r"^(\s*(?:Password|Postgres Password|S3 Admin Access Key|S3 Admin Secret Key|MCP Bearer Token):\s*)(.+)$"
)


class ResourcesDeployRecord(BaseModel):
    """Durable state record for a Deployment-Backend-triggered Resources Dashboard deploy."""

    deploy_id: str
    status: ResourcesDeployStatus = "queued"
    current_label: str = "Queued Resources Dashboard deployment"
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


class ResourcesDeployStatusResponse(BaseModel):
    """Response returned by GET /api/resources/deploy."""

    deploy: ResourcesDeployRecord | None = None


def redact_deploy_log_line(line: str, secret_values: Sequence[str] = ()) -> str:
    """Redacts known secrets and deploy.sh credential banner lines from persisted logs."""
    cleaned = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line).rstrip()
    for value in secret_values:
        if value and len(value) >= 8:
            cleaned = cleaned.replace(value, "[redacted]")
    match = _SENSITIVE_BANNER_RE.match(cleaned)
    if match:
        return f"{match.group(1)}[redacted]"
    return cleaned


def check_remote_env_exists(vps_config: VpsSshConfig, timeout: int = 20) -> bool:
    """Checks that /opt/resource-plane/.env already exists on the VPS."""
    env_path = f"{vps_config.remote_dir}/.env"
    cmd = build_ssh_cmd(vps_config, f"test -f {shlex.quote(env_path)}")
    try:
        res = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True, check=False)
        return res.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def fetch_remote_compose_logs(
    vps_config: VpsSshConfig,
    *,
    tail: int = 40,
    timeout: int = 20,
    secret_values: Sequence[str] = (),
) -> list[str]:
    """Fetches trailing docker compose web logs over SSH for fast failure diagnostics."""
    remote_cmd = (
        f"cd {shlex.quote(vps_config.remote_dir)} && "
        f"docker compose -f docker-compose.prod.yml logs --tail={tail} web 2>&1 || true"
    )
    try:
        res = subprocess.run(
            build_ssh_cmd(vps_config, remote_cmd),
            timeout=timeout,
            capture_output=True,
            text=True,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    output = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
    return [
        redact_deploy_log_line(raw, secret_values)
        for raw in output.splitlines()
        if raw.strip()
    ]


def verify_resources_health(
    target_url: str,
    commit: str,
    *,
    timeout_seconds: float = 90.0,
    poll_interval: float = 3.0,
    http_get: Callable[..., Any] = httpx.get,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Polls https://resources.<APPS_BASE_DOMAIN>/api/health until commit and services match."""
    health_url = f"{target_url.rstrip('/')}/api/health"
    deadline = clock() + timeout_seconds
    last_detail = "no response"

    while True:
        try:
            response = http_get(health_url, timeout=15)
            response.raise_for_status()
            payload = response.json()
            live_commit = payload.get("resources_commit")
            pg_status = (payload.get("postgres") or {}).get("status")
            sw_status = (payload.get("seaweedfs") or {}).get("status")
            if live_commit == commit and pg_status == "healthy" and sw_status == "healthy":
                return
            last_detail = (
                f"resources_commit={live_commit!r} (expected {commit!r}), "
                f"postgres={pg_status!r}, seaweedfs={sw_status!r}"
            )
        except Exception as exc:
            last_detail = str(exc)

        if clock() >= deadline:
            raise RuntimeError(
                f"Resources Dashboard health verification failed at {health_url}: {last_detail}"
            )
        sleep(poll_interval)


def execute_resources_deploy(
    deploy_id: str,
    store: Any,
    *,
    config_fn: Callable[[], dict[str, str]] = configuration,
    checkout_fn: Callable[[Path, str, dict[str, str]], Path] = checkout,
    verify_health_fn: Callable[[str, str], None] = verify_resources_health,
    ssh_check_fn: Callable[[VpsSshConfig], bool] = check_ssh_connection,
    docker_check_fn: Callable[[VpsSshConfig], tuple[bool, str]] = check_remote_docker,
    remote_env_exists_fn: Callable[[VpsSshConfig], bool] = check_remote_env_exists,
    sync_fn: Callable[..., bool] = sync_resource_plane_to_vps,
    remote_deploy_fn: Callable[..., tuple[int, str]] = execute_remote_deploy,
    caddy_route_fn: Callable[..., tuple[bool, str]] = ensure_app_caddy_route,
    compose_logs_fn: Callable[..., list[str]] = fetch_remote_compose_logs,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
) -> ResourcesDeployRecord:
    """Executes one queued single-unit Resources Dashboard deployment job."""
    if not store.jobs("resources").claim(deploy_id, uuid.uuid4().hex):
        return store.jobs("resources").get(deploy_id)
    record = store.jobs("resources").get(deploy_id)

    vps_config: VpsSshConfig | None = None
    secret_values: list[str] = []
    pre_resolution: dict[str, Any] | None = None

    def update(**fields: Any) -> ResourcesDeployRecord:
        nonlocal record
        record = store.jobs("resources").update(deploy_id, **fields)
        return record

    def log(message: str) -> None:
        update(append_logs=[redact_deploy_log_line(message, secret_values)])

    try:
        from sandbox.release_channel import (
            official_release_mode, release_channel, release_image_vars_for,
            resolve_release_for_deployment,
        )

        values = config_fn()
        secret_values = [v for v in values.values() if isinstance(v, str) and len(v) >= 8]
        official = official_release_mode(values)
        required = (
            "WEB_UI_USERNAME", "WEB_UI_PASSWORD", host_ssh.HOST, host_ssh.PRIVATE_KEY,
            "APPS_BASE_DOMAIN",
        )
        if not official:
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
                    raise RuntimeError("Resources Dashboard supports only a saved build waiting checkpoint.")
                update(status="building", current_label="Refreshing build status")
                pre_resolution = prepare_deployment_artifacts(
                    checkpoint.plan, kind="resources", stack=checkpoint.stack or "resource-plane",
                    gh_token=values["GH_TOKEN"], env=values, log=log, checkpoint=checkpoint,
                )
                update(waiting_checkpoint=None)
                log("Using artifacts verified by the explicit Refresh build status action.")
        domain = resolve_apps_base_domain(values["APPS_BASE_DOMAIN"], dotenv=values)
        fqdn = f"resources.{domain}"
        target_url = f"https://{fqdn}"
        raw_cf_token = (
            values.get("CLOUDFLARE_DNS_API_TOKEN")
            or values.get("CLOUDFLARE_API_TOKEN")
            or ""
        ).strip()
        cf_dns_token: str | None = (
            resolve_cloudflare_dns_token(raw_cf_token, dotenv=values) if raw_cf_token else None
        )

        update(
            status="cloning",
            target_url=target_url,
            current_label=f"Checking out {record.commit_short}",
        )

        with tempfile.TemporaryDirectory(prefix="resources-deploy-") as tmp_dir:
            root = Path(tmp_dir)
            source = checkout_fn(root / "release", record.commit, values)
            rp_source = source / "resource-plane"
            if not (rp_source / "deploy.sh").is_file() or not (rp_source / "docker-compose.prod.yml").is_file():
                raise RuntimeError("Checked-out commit is missing resource-plane deployment files.")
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
                raise RuntimeError(
                    f"Cannot connect via SSH to {vps_config.user}@{vps_config.host}:{vps_config.port}."
                )
            docker_ok, docker_msg = docker_check_fn(vps_config)
            if not docker_ok:
                raise RuntimeError(docker_msg)
            if not remote_env_exists_fn(vps_config):
                raise RuntimeError(
                    f"Missing {vps_config.remote_dir}/.env on VPS. Run 'modal-sandbox infra deploy' "
                    "from the CLI first to bootstrap Resource Plane and sync RESOURCE_PLANE_ADMIN_TOKEN."
                )

            update(
                status="building",
                current_label=f"Preparing GHCR image & syncing Resources Dashboard ({record.commit_short})",
            )
            if official:
                release = resolve_release_for_deployment(
                    values, commit=record.commit, channel=release_channel(values)
                )
                image_vars = release_image_vars_for(release)
                image_vars = {"RESOURCES_WEB_IMAGE": image_vars["RESOURCES_WEB_IMAGE"]}
                deployed_commit = release.manifest.commit
            elif pre_resolution is not None:
                image_vars = dict(pre_resolution["image_vars"])
                deployed_commit = record.commit
            elif ensure_images_fn is not None:
                image_vars = ensure_images_fn(
                    "resource-plane", record.commit, gh_token=values["GH_TOKEN"], env=values, log=log,
                )
                deployed_commit = record.commit
            else:
                plan = build_stack_plan("resource-plane", record.commit, env=values)
                resolution = prepare_deployment_artifacts(
                    plan, kind="resources", stack="resource-plane", gh_token=values["GH_TOKEN"],
                    env=values, log=log,
                )
                image_vars = dict(resolution["image_vars"])
                deployed_commit = record.commit
            if not sync_fn(vps_config, source_dir=rp_source):
                raise RuntimeError("Failed synchronizing resource-plane/ files to VPS.")
            log(f"Synchronized resource-plane/ to {vps_config.remote_dir} (preserving .env and .data/).")

            update(
                status="deploying",
                current_label=f"Deploying Resources Dashboard ({record.commit_short})",
            )
            deploy_env = {
                "WEB_UI_USERNAME": values["WEB_UI_USERNAME"],
                "WEB_UI_PASSWORD": values["WEB_UI_PASSWORD"],
                "NEXT_PUBLIC_RESOURCES_COMMIT": deployed_commit,
                **({} if official else ghcr_registry_env(values)),
                **image_vars,
            }
            code, output = remote_deploy_fn(
                vps_config,
                stream=False,
                timeout=900,
                env_vars=deploy_env,
            )
            output_lines = [
                redact_deploy_log_line(line, secret_values)
                for line in output.splitlines()
                if line.strip()
            ]
            if output_lines:
                update(append_logs=output_lines)
            if code != 0:
                raise RuntimeError(f"Resources Dashboard deploy.sh failed with exit code {code}.")

            route_ok, route_msg = caddy_route_fn(
                vps_config,
                "resource-plane",
                fqdn,
                DEFAULT_WEB_UPSTREAM,
                base_domain=domain,
                cf_dns_token=cf_dns_token,
            )
            if not route_ok:
                raise RuntimeError(f"Caddy route convergence failed: {route_msg}")
            log(route_msg)

            verify_health_fn(target_url, record.commit)
            log(f"✅ Resources Dashboard live at {target_url} ({record.commit_short}).")
            return update(
                status="ready",
                target_url=target_url,
                current_label=f"Live at {target_url}",
                waiting_checkpoint=None,
                error=None,
            )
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
        extra_logs: list[str] = []
        if vps_config is not None:
            container_logs = compose_logs_fn(vps_config, tail=40, secret_values=secret_values)
            if container_logs:
                extra_logs.append("--- docker compose logs --tail=40 web ---")
                extra_logs.extend(container_logs)
        err_msg = redact_deploy_log_line(str(exc), secret_values)
        extra_logs.append(f"❌ {err_msg}")
        return update(
            status="failed",
            current_label="Deployment failed",
            error=err_msg,
            append_logs=extra_logs,
        )
