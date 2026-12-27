"""Deploy, verify, and tear down the isolated Staging Factory stack (ADR 0184), and run its Deploy Preview Factory job (ADR 0212)."""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
from typing import Any, Callable, Literal
import uuid

import httpx
from pydantic import BaseModel, Field

from sandbox import host_ssh
from sandbox._deploy_state import utc_now_iso
from sandbox._dashboard_env import (
    DEFAULT_STAGING_APP_SLUG,
    DEFAULT_STAGING_COMPOSE_PROJECT,
    DEFAULT_STAGING_CONTAINER,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
    PREVIEW_DASHBOARD_ORIGIN,
    STAGING_TARGET,
    emit_log,
)
from sandbox.app_deploy._caddy import ensure_app_caddy_route, remove_app_caddy_route
from sandbox.backend_addresses import DEFAULT_STAGING_BACKEND_CONTAINER, staging_backend_origin
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.dashboard_self_deploy import ensure_headless_ssh_config
from sandbox.deployments._artifact_resolution import checkout_stack_plan, prepare_deployment_artifacts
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
from sandbox.preview_release import (
    PROJECT_KEY,
    PreviewPlatform,
    HostPreviewPlatform,
    PreviewState,
    failed_deployment_state,
    preview_checkpoint,
    retire_preview_web,
    staging_route_snippet,
    verify_preview_backend,
)
from sandbox.resources_deploy import redact_deploy_log_line
from sandbox.dashboard_stack_deploy import (
    deploy_vps_nextjs_stack,
    find_dashboard_source_dir,
    sync_dashboard_to_vps,
)

# The only service the Preview backend deploy starts. Scoping the compose up to it means the backend step never
# removes or recreates factory-staging-web, which stays up until its Vercel alias is verified (ADR 0212, decision 7).
DEFAULT_STAGING_BACKEND_SERVICE = "factory-staging-backend"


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
) -> int:
    """Deploys the Preview backend to /opt/factory-staging at staging.<APPS_BASE_DOMAIN>; the web container is retired."""

    def _wire_staging(
        target_cfg: VpsSshConfig,
        resolved_base: str,
        upstream: str,
        resolved_cf: str,
        _env_map: dict[str, str],
        _root: Path,
    ) -> tuple[bool, str]:
        fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{resolved_base}"
        # The Preview API host (preview-api.<base>) rides in the same managed snippet as the Preview browser route.
        content = staging_route_snippet(fqdn, upstream, resolved_base, web_upstream=STAGING_TARGET.upstream)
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
        verify_preview_backend(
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
        control_plane_url=staging_backend_origin(dotenv),
        dashboard_commit=dashboard_commit,
        local_build=local_build,
        ensure_images_fn=ensure_images_fn,
        services=(DEFAULT_STAGING_BACKEND_SERVICE,),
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


# --- Deployment Backend job kind `staging`: Deploy Preview Factory (ADR 0212, #765) ---------------------------------

StagingDeployStatus = Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"]


class StagingDeployRecord(BaseModel):
    """Durable state record for a Deployment-Backend-triggered Preview Factory deploy."""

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
    preview: PreviewState | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class StagingDeployStatusResponse(BaseModel):
    """Response returned by GET /api/staging/deploy."""

    deploy: StagingDeployRecord | None = None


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


def execute_staging_deploy(
    deploy_id: str,
    store: Any,
    *,
    config_fn: Callable[[], dict[str, str]] = configuration,
    checkout_fn: Callable[[Path, str, dict[str, str]], Path] = checkout,
    ssh_check_fn: Callable[[VpsSshConfig], bool] = check_ssh_connection,
    docker_check_fn: Callable[[VpsSshConfig], tuple[bool, str]] = check_remote_docker,
    deploy_fn: Callable[..., int] = deploy_staging,
    revision_fn: Callable[[], str] = staging_revision,
    ensure_images_fn: Callable[..., dict[str, str]] | None = None,
    preview_fn: Callable[[Mapping[str, str], str], PreviewPlatform] = HostPreviewPlatform,
    retire_fn: Callable[[VpsSshConfig, str], None] | None = None,
) -> StagingDeployRecord:
    """Runs one queued Deploy Preview Factory job in saved steps: backend, Vercel release, alias, then web retirement.

    Each completed step is saved on the record before the next one starts. A Vercel wait is a durable checkpoint
    advanced only by an explicit Refresh (ADR 0200). A failure stops the job, keeps the checkpoint, and leaves the
    web container running. A completed step is never submitted again.
    """
    jobs = store.jobs("staging")
    if not jobs.claim(deploy_id, uuid.uuid4().hex):
        return jobs.get(deploy_id)
    record = jobs.get(deploy_id)
    secret_values: list[str] = []
    pre_resolution: dict[str, Any] | None = None
    raw_preview = getattr(record, "preview", None)
    state = raw_preview if isinstance(raw_preview, PreviewState) else PreviewState.model_validate(raw_preview or {})

    def update(**fields: Any) -> StagingDeployRecord:
        nonlocal record
        record = jobs.update(deploy_id, **fields)
        return record

    def log(message: str) -> None:
        update(append_logs=[redact_deploy_log_line(message, secret_values)])

    def save(**changes: Any) -> None:
        nonlocal state
        state = state.model_copy(update=changes)
        update(preview=state.model_dump())

    def wait_for(provider_state: str) -> WaitingForProvider:
        checkpoint = preview_checkpoint(commit=record.commit, state=state, provider_state=provider_state)
        return WaitingForProvider(checkpoint, provider_state)

    try:
        from sandbox.release_channel import official_release_mode

        values = config_fn()
        secret_values = [v for v in values.values() if isinstance(v, str) and len(v) >= 8]
        required = (
            "WEB_UI_USERNAME", "WEB_UI_PASSWORD", host_ssh.HOST, host_ssh.PRIVATE_KEY,
            "APPS_BASE_DOMAIN", PROJECT_KEY,
        )
        if not official_release_mode(values):
            required = ("GH_TOKEN", "GH_ORG_NAME", *required)
        missing = [key for key in required if not host_ssh.setting(values, key).strip()]
        if missing:
            raise ValueError("Missing required deployment settings: " + ", ".join(missing))

        validate_commit(record.commit)
        refreshing_deployment = False
        raw_checkpoint = getattr(record, "waiting_checkpoint", None)
        if raw_checkpoint is not None:
            checkpoint = WaitingCheckpoint.model_validate(raw_checkpoint)
            if checkpoint.refresh_requested_at:
                if checkpoint.wait_kind == "build" and checkpoint.plan:
                    update(status="building", current_label="Refreshing build status")
                    pre_resolution = prepare_deployment_artifacts(
                        checkpoint.plan, kind="staging", stack=checkpoint.stack or "dashboard",
                        gh_token=values["GH_TOKEN"], env=values, log=log, checkpoint=checkpoint,
                    )
                    update(waiting_checkpoint=None)
                    log("Using artifacts verified by the explicit Refresh build status action.")
                elif checkpoint.wait_kind == "deployment":
                    refreshing_deployment = True
                    update(waiting_checkpoint=None)
                else:
                    raise RuntimeError("Deploy Preview Factory supports only a saved build or deployment checkpoint.")
        domain = resolve_apps_base_domain(values["APPS_BASE_DOMAIN"], dotenv=values)
        target_url = PREVIEW_DASHBOARD_ORIGIN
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
            platform = preview_fn(values, domain)

            def _ensure_images(stack: str, target_sha: str | None = None, **kwargs) -> dict[str, str]:
                if pre_resolution is not None:
                    return dict(pre_resolution["image_vars"])
                if ensure_images_fn is not None:
                    return ensure_images_fn(stack, target_sha, **kwargs)
                # The checkout being deployed plans its own input-addressed images (ADR 0215; #776).
                plan = checkout_stack_plan(stack, target_sha or record.commit, source, env=values)
                resolution = prepare_deployment_artifacts(
                    plan, kind="staging", stack=stack, gh_token=values["GH_TOKEN"],
                    env=values, log=log,
                )
                return dict(resolution["image_vars"])

            # Step 1: the Preview backend. Its role and data directory come from the staging .env, never a default.
            if not state.backend_verified:
                update(status="deploying", current_label=f"Deploying Preview backend ({record.commit_short})")
                code = deploy_fn(
                    vps_config,
                    factory_root=source,
                    dotenv=values,
                    dashboard_commit=record.commit,
                    ensure_images_fn=_ensure_images,
                    stream=False,
                    log_cb=log,
                )
                if code != 0:
                    raise RuntimeError(f"Preview backend deploy failed with exit code {code}.")
                save(backend_verified=True)
                log(f"✓ Preview backend deployed and verified ({record.commit_short}).")

            # Step 2: the Vercel Preview release. Its role and commit writes precede the upload, and it is submitted once.
            if state.deployment_id is None:
                update(status="deploying", current_label=f"Releasing Vercel Preview ({record.commit_short})")
                release = platform.release(record.commit)
                save(deployment_id=release.deployment_id, deployment_url=release.url,
                     deployment_state=release.state or "QUEUED")
                log(f"Vercel Preview deployment {release.deployment_id} submitted for {record.commit_short}.")
                raise wait_for(f"Waiting for the Vercel Preview build ({state.deployment_state}) — Refresh deployment status")
            if not state.release_ready:
                if not refreshing_deployment:
                    raise wait_for("Waiting for the Vercel Preview build — Refresh deployment status")
                deployment_state = platform.deployment_state(state.deployment_id or "")
                save(deployment_state=deployment_state, release_ready=deployment_state == "READY")
                if failed_deployment_state(deployment_state):
                    raise RuntimeError(
                        f"Vercel Preview deployment {state.deployment_id} ended {deployment_state}; no alias was set."
                    )
                if not state.release_ready:
                    raise wait_for(f"Waiting for the Vercel Preview build ({deployment_state}) — Refresh deployment status")
                log(f"✓ Vercel Preview deployment {state.deployment_id} is READY.")

            # Step 3: alias the Preview alias to the ready deployment. Any outcome but `aliased` stops the job.
            if state.alias is None:
                if not state.deployment_url:
                    raise RuntimeError("Vercel did not report the Preview deployment URL; no alias was set.")
                result = platform.alias(state.deployment_url)
                save(alias=result.as_record())
                if result.state != "aliased":
                    raise RuntimeError(
                        f"Vercel alias {result.alias} is {result.state}: {result.detail or 'no detail'}. "
                        f"{DEFAULT_STAGING_CONTAINER} is kept; check the alias on Vercel before redeploying."
                    )
                log(f"✓ Vercel alias {result.alias} set.")
                raise wait_for(f"Alias set — Refresh deployment status to verify {target_url} and retire {DEFAULT_STAGING_CONTAINER}")

            # Step 4: after an explicit Refresh, the Preview origin must serve the pinned commit before the web container goes.
            if not state.verified:
                if not refreshing_deployment:
                    raise wait_for(f"Alias set — Refresh deployment status to verify {target_url}")
                try:
                    live = revision_fn()
                    reason = ""
                except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                    live, reason = "", str(exc)
                if live != record.commit:
                    detail = reason or f"{target_url} reports {live or 'no commit'}"
                    raise wait_for(f"{detail}; expected {record.commit_short}. Refresh deployment status again.")
                save(verified=True)
                log(f"✓ {target_url} serves {record.commit_short}.")
            # Step 5: only a verified alias retires the web container, so the Preview never loses its surface early.
            if not state.web_retired:
                # The retired route keeps the Preview backend origin this run's values configure, not the default.
                retire = retire_fn or partial(retire_preview_web, backend_origin=staging_backend_origin(values))
                retire(vps_config, domain)
                save(web_retired=True)
                log(f"✓ Retired {DEFAULT_STAGING_CONTAINER}; Preview is served by Vercel.")
            return update(status="ready", target_url=target_url, current_label=f"Preview live at {target_url}",
                          waiting_checkpoint=None, error=None)
    except WaitingForProvider as waiting:
        cp = waiting.checkpoint
        log(waiting.message)
        label = (
            f"Waiting for GitHub image build ({cp.commit[:7]}) — Refresh build status"
            if cp.wait_kind == "build" else waiting.message
        )
        return update(status="waiting", current_label=label, waiting_checkpoint=cp, error=None)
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
