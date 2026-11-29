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

from fastapi import APIRouter, HTTPException
import httpx
import modal
from pydantic import BaseModel, Field

from sandbox._deploy_state import (
    create_deploy_job,
    get_deploy_job,
    get_latest_deploy_job,
    update_deploy_job,
    utc_now_iso,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route
from sandbox.caddy_wildcard import (
    DEFAULT_WEB_UPSTREAM,
    resolve_apps_base_domain,
    resolve_cloudflare_dns_token,
)
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.deployments._configuration import APP_NAME, configuration, deployment_client_kwargs
from sandbox.deployments._ghcr import ensure_stack_images, ghcr_registry_env
from sandbox.deployments._source import checkout, resolve_main, validate_commit
from sandbox.infra_deploy import (
    VpsSshConfig,
    build_ssh_cmd,
    check_remote_docker,
    check_ssh_connection,
    execute_remote_deploy,
    resolve_vps_ssh_config,
    sync_resource_plane_to_vps,
)

ResourcesDeployStatus = Literal["queued", "cloning", "building", "deploying", "ready", "failed"]

_RESOURCES_DEPLOYS_SUBDIR = "resources-deploys"
_SENSITIVE_BANNER_RE = re.compile(
    r"^(\s*(?:Password|Postgres Password|S3 Admin Access Key|S3 Admin Secret Key|MCP Bearer Token):\s*)(.+)$"
)

resources_deploy_router = APIRouter(tags=["resources-deploy"])


class ResourcesDeployConflictError(RuntimeError):
    """Raised when a Resources Dashboard or conflicting VPS deployment is active."""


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
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class ResourcesDeployStatusResponse(BaseModel):
    """Response returned by GET /api/resources/deploy."""

    deploy: ResourcesDeployRecord | None = None


class ResourcesDeployStateMixin:
    """DeploymentState mixin persisting ResourcesDeployRecord JSON files."""

    def create_resources_deploy(self) -> ResourcesDeployRecord:
        """Persists a new queued ResourcesDeployRecord if no non-stale active deploy is running."""
        return create_deploy_job(
            self,
            subdir=_RESOURCES_DEPLOYS_SUBDIR,
            model_cls=ResourcesDeployRecord,
            conflict_exc_cls=ResourcesDeployConflictError,
            conflict_noun="Resources Dashboard deployment",
            build_record=lambda: ResourcesDeployRecord(
                deploy_id=f"res-{uuid.uuid4().hex[:12]}",
                current_label="Queued Resources Dashboard deployment",
            ),
        )

    def get_resources_deploy(self, deploy_id: str, *, reload: bool = True) -> ResourcesDeployRecord | None:
        """Loads one ResourcesDeployRecord by ID."""
        return get_deploy_job(
            self,
            subdir=_RESOURCES_DEPLOYS_SUBDIR,
            model_cls=ResourcesDeployRecord,
            deploy_id=deploy_id,
            reload=reload,
        )

    def get_latest_resources_deploy(self, *, reload: bool = True) -> ResourcesDeployRecord | None:
        """Returns the most recent ResourcesDeployRecord, if any."""
        return get_latest_deploy_job(
            self,
            subdir=_RESOURCES_DEPLOYS_SUBDIR,
            model_cls=ResourcesDeployRecord,
            reload=reload,
        )

    def update_resources_deploy(
        self,
        deploy_id: str,
        *,
        append_logs: list[str] | None = None,
        **updates: Any,
    ) -> ResourcesDeployRecord:
        """Reloads, updates fields/logs on a ResourcesDeployRecord, and commits."""
        return update_deploy_job(
            self,
            subdir=_RESOURCES_DEPLOYS_SUBDIR,
            model_cls=ResourcesDeployRecord,
            deploy_id=deploy_id,
            missing_label="Resources Dashboard deploy",
            append_logs=append_logs,
            **updates,
        )


def redact_deploy_log_line(line: str, secret_values: Sequence[str] = ()) -> str:
    """Redacts known secrets and deploy.sh credential banner lines from persisted logs."""
    cleaned = line.rstrip()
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


def _store():
    from sandbox.deployments._state import DeploymentClient

    return DeploymentClient(
        lambda operation, args, kwargs: modal.Function.from_name(
            APP_NAME, "deployment_state_operation", **deployment_client_kwargs()
        ).remote(operation, args, kwargs)
    )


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
    ensure_images_fn: Callable[..., dict[str, str]] = ensure_stack_images,
) -> ResourcesDeployRecord:
    """Executes one queued single-unit Resources Dashboard deployment job."""
    if not store.claim_resources_deployment(deploy_id, uuid.uuid4().hex):
        return store.get_resources_deploy(deploy_id)
    record = store.get_resources_deploy(deploy_id)

    vps_config: VpsSshConfig | None = None
    secret_values: list[str] = []

    def update(**fields: Any) -> ResourcesDeployRecord:
        nonlocal record
        record = store.update_resources_deploy(deploy_id, **fields)
        return record

    def log(message: str) -> None:
        update(append_logs=[redact_deploy_log_line(message, secret_values)])

    try:
        values = config_fn()
        secret_values = [v for v in values.values() if isinstance(v, str) and len(v) >= 8]
        required = (
            "GH_TOKEN",
            "GH_ORG_NAME",
            "WEB_UI_USERNAME",
            "WEB_UI_PASSWORD",
            "RESOURCE_PLANE_SSH_HOST",
            "RESOURCE_PLANE_SSH_PRIVATE_KEY",
            "APPS_BASE_DOMAIN",
        )
        missing = [key for key in required if not values.get(key, "").strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))

        validate_commit(record.commit)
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
            key_file.write_text(values["RESOURCE_PLANE_SSH_PRIVATE_KEY"].rstrip() + "\n", encoding="utf-8")
            key_file.chmod(0o600)
            raw_port = values.get("RESOURCE_PLANE_SSH_PORT", "").strip()
            vps_config = resolve_vps_ssh_config(
                host=values["RESOURCE_PLANE_SSH_HOST"],
                user=values.get("RESOURCE_PLANE_SSH_USER") or None,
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
            image_vars = ensure_images_fn(
                "resource-plane",
                record.commit,
                gh_token=values["GH_TOKEN"],
                env=values,
                log=log,
            )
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
                "NEXT_PUBLIC_RESOURCES_COMMIT": record.commit,
                **ghcr_registry_env(values),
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
                error=None,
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


def enqueue_resources() -> ResourcesDeployRecord:
    """Pins remote main and dispatches a single-unit Resources Dashboard deployment."""
    try:
        values = configuration()
        commit = resolve_main(values)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc

    database = _store()
    try:
        record = database.create_resources_deploy()
        record = database.update_resources_deploy(
            record.deploy_id,
            commit=commit,
            commit_short=commit[:7],
        )
        modal.Function.from_name(APP_NAME, "run_resources_deploy", **deployment_client_kwargs()).spawn(record.deploy_id)
    except ResourcesDeployConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        if "record" in locals():
            database.fail_resources_dispatch(record.deploy_id)
        raise
    return record


@resources_deploy_router.post(
    "/api/resources/deploy",
    response_model=ResourcesDeployRecord,
    status_code=202,
)
def trigger_resources_deploy() -> ResourcesDeployRecord:
    """Queues an async Resources Dashboard build and deploy from GitHub main."""
    return enqueue_resources()


@resources_deploy_router.get(
    "/api/resources/deploy",
    response_model=ResourcesDeployStatusResponse,
)
def get_latest_resources_deploy() -> ResourcesDeployStatusResponse:
    """Returns the latest Resources Dashboard deployment record, if one exists."""
    return ResourcesDeployStatusResponse(deploy=_store().get_latest_resources_deploy())


@resources_deploy_router.get(
    "/api/resources/deploy/{deploy_id}",
    response_model=ResourcesDeployRecord,
)
def get_resources_deploy(deploy_id: str) -> ResourcesDeployRecord:
    """Returns current durable status and logs for one Resources Dashboard deployment."""
    record = _store().get_resources_deploy(deploy_id)
    if record is None:
        raise HTTPException(404, f"Resources Dashboard deploy '{deploy_id}' not found")
    return record
