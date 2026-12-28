"""Hosting a Builder Workspace: resume its sandbox, attach to the chosen one, or boot a new one (ADR 0121)."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import time
from typing import Any, Callable, Literal

import modal

from sandbox.core import LaunchRequest, LaunchResponse

from ._coordination import _stale
from ._features import (
    BOOTING_PREFIX,
    BUILDER_APP_NAME,
    FeatureRequirements,
    SandboxFeatures,
    features_for_app,
    features_from_launch,
    unmet,
)
from ._models import FactoryAppRecord, LaunchRequestRecord, LaunchStatus
from ._stages import stage
from ._sandbox_t3 import probe_t3_ready
from ._store import FactoryStateStore

logger = logging.getLogger(__name__)

SANDBOX_WAIT_TIMEOUT_SECS = 300.0
SANDBOX_BOOT_STALE_SECS = 420.0
SANDBOX_POLL_INTERVAL_SECS = 1.0
FRESH_SANDBOX_SECS = 600.0


class SandboxChoiceError(ValueError):
    """The sandbox picked for a Builder Workspace cannot host it."""


@dataclass(frozen=True)
class AcquiredSandbox:
    """The running sandbox that hosts a Builder Workspace."""

    sandbox: Any
    response: LaunchResponse
    is_new: bool = False
    t3_meta: dict[str, Any] | None = None
    resume_step: LaunchStatus | None = None
    reused_app_sandbox: bool = False


def check_sandbox_choice(store: FactoryStateStore, app: FactoryAppRecord | Any, sandbox_id: str) -> SandboxFeatures:
    """Returns the recorded features of a chosen sandbox, or raises SandboxChoiceError if it cannot host `app`."""
    record = store.get_sandbox_features(sandbox_id)
    if record is None:
        raise SandboxChoiceError(f"Sandbox {sandbox_id} has no recorded Sandbox Features, so the Builder cannot use it.")
    if record.status == "booting" and _stale(record.updated_at, SANDBOX_BOOT_STALE_SECS):
        raise SandboxChoiceError(f"Sandbox {sandbox_id} stopped responding while booting.")
    missing = unmet(FeatureRequirements.for_app(app), record)
    if missing:
        raise SandboxChoiceError(f"Sandbox {sandbox_id} does not provide the selected Sandbox Features: {', '.join(missing)}.")
    return record


@dataclass(frozen=True)
class SandboxObservation:
    """What one liveness probe observed about a sandbox."""

    state: Literal["running", "terminated", "unknown"]
    exit_code: int | None = None
    created_at: str | None = None
    timeout_secs: int | None = None


def _tag_value(tags: Any, key: str) -> str | None:
    if not isinstance(tags, dict):
        return None
    value = tags.get(key)
    return value if isinstance(value, str) and value else None


def probe_sandbox_observation(
    client_for_profile_fn: Callable[[str | None], Any],
    sandbox_from_id_fn: Callable[..., Any],
    sandbox_id: str | None,
    profile: str | None,
) -> SandboxObservation:
    """Checks whether a sandbox is alive and captures available stop evidence.

    A named profile uses that profile's client; an unnamed probe resolves the
    configured active Modal Profile (the environment client only when none is
    configured). An unnamed profile resolution error (such as `ProfileConfigError`)
    propagates rather than falling back to the environment client, while a named
    profile keeps the probe's unknown outcome. A missing sandbox is confirmed
    terminated without an exit code. A transient network or probe error stays unknown
    and is never treated as termination.
    """
    if not sandbox_id:
        return SandboxObservation("unknown")
    try:
        client = client_for_profile_fn(profile)
    except Exception:
        if profile:
            return SandboxObservation("unknown")
        raise
    try:
        sb = sandbox_from_id_fn(sandbox_id, client=client)
    except modal.exception.NotFoundError:
        return SandboxObservation("terminated")
    except Exception:
        return SandboxObservation("unknown")
    if sb is None:
        return SandboxObservation("terminated")
    try:
        poll_code = sb.poll()
    except modal.exception.NotFoundError:
        return SandboxObservation("terminated")
    except Exception:
        return SandboxObservation("unknown")
    try:
        tags = sb.get_tags() if hasattr(sb, "get_tags") else {}
    except Exception:
        tags = {}
    raw_timeout = _tag_value(tags, "timeout_secs")
    try:
        timeout_secs = int(raw_timeout) if raw_timeout is not None else None
    except (TypeError, ValueError):
        timeout_secs = None
    created_at = _tag_value(tags, "created_at")
    return SandboxObservation(
        "running" if poll_code is None else "terminated",
        exit_code=poll_code,
        created_at=created_at,
        timeout_secs=timeout_secs,
    )


def probe_sandbox_liveness(
    client_for_profile_fn: Callable[[str | None], Any],
    sandbox_from_id_fn: Callable[..., Any],
    sandbox_id: str | None,
    profile: str | None,
) -> Literal["running", "terminated", "unknown"]:
    """Checks whether a sandbox is alive, confirmed terminated/missing, or transiently unreachable."""
    return probe_sandbox_observation(
        client_for_profile_fn, sandbox_from_id_fn, sandbox_id, profile
    ).state


def _wait_for_booting(
    store: FactoryStateStore,
    app: FactoryAppRecord,
    target: str,
    *,
    record_progress: Callable[[LaunchStatus, str, str | None], None],
    assert_active: Callable[[], None],
    wait_timeout_secs: float,
    poll_interval_secs: float,
) -> str:
    """Waits for the sandbox this prompt queued behind; returns its real id once it has booted."""
    deadline = time.monotonic() + wait_timeout_secs
    announced = False
    while target.startswith(BOOTING_PREFIX):
        assert_active()
        current = store.get_app(app.app_id)
        promoted = current.requested_sandbox_id if current else None
        if promoted and promoted != target:
            target = promoted
            continue
        record = store.get_sandbox_features(target)
        if record is None:
            current = store.get_app(app.app_id)
            if current and current.requested_sandbox_id != target:
                continue
            raise SandboxChoiceError("The sandbox this prompt was queued behind failed to boot.")
        if _stale(record.updated_at, SANDBOX_BOOT_STALE_SECS):
            raise SandboxChoiceError("The sandbox this prompt was queued behind stopped responding while booting.")
        if not announced:
            record_progress("launching_sandbox", "Waiting for sandbox", "Another prompt is booting this sandbox; waiting to attach...")
            announced = True
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting {int(wait_timeout_secs)}s for sandbox {target} to boot.")
        time.sleep(poll_interval_secs)
    return target


def _attach(
    store: FactoryStateStore,
    app: FactoryAppRecord,
    sandbox_id: str,
    *,
    get_running_sandbox: Callable[[str | None, str | None], Any | None],
    record_progress: Callable[[LaunchStatus, str, str | None], None],
) -> AcquiredSandbox:
    record = check_sandbox_choice(store, app, sandbox_id)
    sb = get_running_sandbox(sandbox_id, app.profile)
    if sb is None:
        raise SandboxChoiceError(f"Sandbox {sandbox_id} is no longer running.")
    if not record.t3_url:
        raise SandboxChoiceError(f"Sandbox {sandbox_id} was recorded without a T3 Code Server URL.")
    t3_meta = probe_t3_ready(sb)
    if t3_meta is None and not _stale(record.created_at, FRESH_SANDBOX_SECS):
        raise SandboxChoiceError(f"The T3 Code Server in sandbox {sandbox_id} is not responding.")
    record_progress("launching_sandbox", "Attaching to sandbox", f"Using running sandbox {sandbox_id} (skipping container boot)...")
    response = LaunchResponse(
        sandbox_id=sandbox_id, app_name=record.app_name or BUILDER_APP_NAME,
        sandbox_name=record.sandbox_name or sandbox_id, t3_url=record.t3_url,
    )
    return AcquiredSandbox(sandbox=sb, response=response, t3_meta=t3_meta)


def _boot_new(
    *,
    store: FactoryStateStore,
    app: FactoryAppRecord,
    launch: LaunchRequestRecord,
    launch_fn: Callable[..., Any],
    terminate_quietly: Callable[..., None],
    log_cb: Callable[[str], None] | None,
    record_progress: Callable[[LaunchStatus, str, str | None], None],
) -> AcquiredSandbox:
    if app.provider == "antigravity" and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.sign_ins import SignIns
        if not any(row["eligible"] for row in SignIns(store.database).eligibility("antigravity")):
            raise ValueError("Antigravity sign-in is required. Sign in under Settings → Providers, then retry Builder.")

    store.begin_booting_sandbox(launch.request_id, features_for_app(app))
    record_progress("launching_sandbox", stage("launching_sandbox").progress_label, "Starting a fresh Modal sandbox...")
    launch_resp = None
    try:
        effective_vm = bool(app.vm or app.xfce)
        effective_rn = bool(app.mobile_app or app.react_native)
        req = LaunchRequest(
            repo=None, testing=app.testing, full_clone=app.full_clone, name=BUILDER_APP_NAME,
            vm=effective_vm, memory=app.memory if effective_vm else None, no_cloudflare=app.no_cloudflare,
            react_native=effective_rn, metro_port=app.metro_port,
            modal=app.modal, profile=app.profile, sops=app.sops,
            xfce=app.xfce, xfce_port=app.xfce_port, xfce_password=app.xfce_password,
        )
        running = launch_fn(req, log_cb=log_cb)
        sb, launch_resp = (running.sandbox, running.response) if hasattr(running, "response") else running
        if not launch_resp.t3_url:
            raise RuntimeError("Modal sandbox did not expose a T3 Code Server tunnel URL.")
        store.promote_booting_sandbox(
            launch.request_id, features_from_launch(req, launch_resp, origin="builder", profile=app.profile)
        )
    except Exception:
        if launch_resp is not None:
            terminate_quietly(launch_resp.sandbox_id, profile=app.profile, reason="sandbox_boot_failure")
        try:
            store.fail_booting_sandbox(launch.request_id)
        except Exception:
            logger.exception("Failed withdrawing booting sandbox record after launch failure")
        raise
    return AcquiredSandbox(sandbox=sb, response=launch_resp, is_new=True)


def acquire_sandbox_for_app(
    *,
    store: FactoryStateStore,
    app: FactoryAppRecord,
    launch: LaunchRequestRecord,
    resumable_steps: tuple[LaunchStatus, ...],
    get_running_sandbox: Callable[[str | None, str | None], Any | None],
    launch_fn: Callable[..., Any],
    terminate_quietly: Callable[..., None],
    log_cb: Callable[[str], None] | None = None,
    record_progress: Callable[[LaunchStatus, str, str | None], None],
    assert_active: Callable[[], None],
    wait_timeout_secs: float = SANDBOX_WAIT_TIMEOUT_SECS,
    poll_interval_secs: float = SANDBOX_POLL_INTERVAL_SECS,
) -> AcquiredSandbox:
    """Resumes the workspace's own sandbox, attaches to the chosen one, or boots a new one."""
    resume_step = launch.resume_from_step
    if resume_step in resumable_steps and app.sandbox_id and app.t3_url:
        existing_sb = get_running_sandbox(app.sandbox_id, app.profile)
        if existing_sb is not None:
            resp = LaunchResponse(
                sandbox_id=app.sandbox_id, app_name=app.slug, sandbox_name=app.sandbox_name or app.slug, t3_url=app.t3_url,
            )
            record_progress(
                resume_step, stage(resume_step).resume_label,
                f"Reusing active sandbox {app.sandbox_id}; resuming from {resume_step}...",
            )
            return AcquiredSandbox(sandbox=existing_sb, response=resp, resume_step=resume_step, reused_app_sandbox=True)

    target = app.requested_sandbox_id
    if target is None:
        return _boot_new(
            store=store, app=app, launch=launch, launch_fn=launch_fn, terminate_quietly=terminate_quietly,
            log_cb=log_cb, record_progress=record_progress,
        )
    target = _wait_for_booting(
        store, app, target, record_progress=record_progress, assert_active=assert_active,
        wait_timeout_secs=wait_timeout_secs, poll_interval_secs=poll_interval_secs,
    )
    assert_active()
    return _attach(store, app, target, get_running_sandbox=get_running_sandbox, record_progress=record_progress)
