"""Selective Core Factory Stack deployment with rollback-before-admission (ADR 0215 amendment)."""

from __future__ import annotations

from pathlib import Path
import tempfile
import time
import uuid

from ._drift import RevisionRefused, require_running_revision
from ._progress import (
    DeploymentProgress, ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider,
)
from ._runtime import DeploymentRuntime
from ._runtime_ops import target_fingerprints
from ._source import validate_commit

_COMPONENTS = {
    "backend": "factory-backend",
    "vercel_dashboard": "vercel-dashboard",
}
_CORE_KEYS = ("backend", "vercel_dashboard")


def _supports(runtime, name: str) -> bool:
    return callable(getattr(type(runtime), name, None))


def _pinned_commit_accepted(store, commit: str) -> bool:
    """True when the most recent accepted Core Factory Stack record names the pinned commit (ADR 0215, 2026-12-24)."""
    # Local import: deployment_host reaches this package through _execution, so a top-level import would form a cycle.
    from sandbox.deployment_host._acceptance import accepted_target

    accepted = accepted_target(store)
    return accepted is not None and accepted["commit"] == commit


def _close_gates(store, runtime, deploy_id: str) -> None:
    store.close_admission(deploy_id)
    if _supports(runtime, "close_maintenance"):
        try:
            runtime.close_maintenance(deploy_id)
        except Exception:
            try:
                store.open_admission(deploy_id)
            except Exception:
                pass
            raise


def _open_gates(store, runtime, deploy_id: str) -> None:
    errs: list[Exception] = []
    if _supports(runtime, "open_maintenance"):
        try:
            runtime.open_maintenance(deploy_id)
        except Exception as exc:
            errs.append(exc)
    try:
        store.open_admission(deploy_id)
    except Exception as exc:
        errs.append(exc)
    if errs:
        raise errs[0]


def _record_artifacts(progress: DeploymentProgress, runtime, commit: str) -> None:
    artifacts = runtime.artifacts_for(commit) if _supports(runtime, "artifacts_for") else []
    if artifacts:
        progress.artifacts(artifacts)
    outcomes = runtime.outcomes_for(commit) if _supports(runtime, "outcomes_for") else []
    for outcome in outcomes:
        component = outcome.get("component")
        action = outcome.get("action")
        existing = progress.outcomes_for(component) if component else []
        if any(item.get("action") == action and item.get("fingerprint") == outcome.get("fingerprint")
               and item.get("status") == outcome.get("status") for item in existing):
            continue
        fields = {k: v for k, v in outcome.items() if k not in {"component", "action", "status"}}
        progress.outcome(component, action, status=outcome.get("status", "passed"), **fields)


def _compute_changes(progress: DeploymentProgress, runtime, plan, commit: str, old_values: dict):
    if plan is not None:
        all_targets = target_fingerprints(plan, runtime.values)
        targets = {key: all_targets[key] for key in _CORE_KEYS if key in all_targets}
        applied = progress.applied()
        if applied:
            changes = {key: applied.get(key) != value for key, value in targets.items()}
        else:
            changes = {key: True for key in targets}
        return changes, targets
    targets = {}
    if _supports(runtime, "component_changes"):
        changes = runtime.component_changes(commit, old_values or {})
    else:
        changes = {key: True for key in _CORE_KEYS}
    return {key: bool(changes.get(key)) for key in _CORE_KEYS}, targets


def _should_run(progress: DeploymentProgress, key: str, changes: dict, component: str) -> bool:
    if not changes.get(key, False):
        return False
    last = progress.last_outcome(component)
    if last and last.get("status") == "passed" and last.get("action") in {"updated", "unchanged", "verified"}:
        return False
    return True


def _complete(progress: DeploymentProgress, key: str, changes: dict, targets: dict, *, action: str = "updated",
              detail: str | None = None):
    component = _COMPONENTS[key]
    fingerprint = targets.get(key)
    progress.outcome(component, action, fingerprint=fingerprint, detail=detail)
    if action == "updated" and fingerprint:
        progress.mark_applied(key, fingerprint)


def _waiting_label(checkpoint: WaitingCheckpoint) -> str:
    if checkpoint.wait_kind == "build":
        return f"Waiting for GitHub image build ({checkpoint.commit[:7]}) — Refresh build status"
    return f"Waiting for Vercel Deployment Dashboard ({checkpoint.commit[:7]}) — Refresh deployment status"


def _ensure_images(progress, runtime, commit: str, source: Path, plan):
    checkpoint = progress.refresh_checkpoint()
    if checkpoint is not None and checkpoint.wait_kind == "build":
        progress.phase("images", lambda: runtime.ensure_images(commit, source, plan, checkpoint=checkpoint))
        progress.update(waiting_checkpoint=None)
        return
    if plan is not None:
        progress.phase("images", lambda: runtime.ensure_images(commit, source, plan))
    else:
        progress.phase("images", lambda: runtime.ensure_images(commit, source))
    progress.update(waiting_checkpoint=None)


def _replace_backend(runtime, source: Path, new_secret: str, commit: str) -> None:
    runtime.stop_backend()
    runtime.deploy_backend(source, new_secret)
    runtime.verify_backend(commit)


def _restore(runtime, record, previous: dict, old_values: dict) -> None:
    del old_values
    with tempfile.TemporaryDirectory(prefix="factory-restore-") as temporary:
        source = runtime.checkout(Path(temporary) / "previous", previous["commit"])
        runtime.stop_backend()
        runtime.deploy_backend(source, record.previous_config_secret)
        runtime.verify_backend(previous["commit"])


def execute(deploy_id, store, *, runtime_factory=DeploymentRuntime, clock=time.monotonic, sleep=time.sleep):
    owner = uuid.uuid4().hex
    if not store.jobs("dashboard").claim(deploy_id, owner):
        return store.jobs("dashboard").get(deploy_id)
    progress = DeploymentProgress(store, deploy_id)
    update = progress.update
    log = progress.log
    record = progress.record

    closed = False
    stopped = False
    backend_replaced = False
    host_stack_ready = False
    previous: dict | None = None
    old_values: dict[str, str] = {}
    changes: dict[str, bool] = {}
    runtime = None
    prepared_build_refresh = False
    try:
        runtime = runtime_factory(log)
        validate_commit(record.commit)
        deployment_refresh = progress.refresh_checkpoint()
        if (deployment_refresh is not None and deployment_refresh.wait_kind == "build"
                and deployment_refresh.plan):
            progress.phase(
                "images",
                lambda: runtime.ensure_images(
                    record.commit, Path("."), deployment_refresh.plan, checkpoint=deployment_refresh,
                ),
            )
            progress.update(waiting_checkpoint=None)
            prepared_build_refresh = True
        if deployment_refresh is not None and deployment_refresh.wait_kind == "deployment":
            target = getattr(runtime, "origin", None) or (
                f"https://{runtime.domain}" if getattr(runtime, "domain", None) else None
            )
            host_stack_ready = True
            update(status="deploying", current_label="Refreshing Vercel Dashboard deployment status")
            saved_plan = deployment_refresh.plan or {}
            progress.phase(
                "vercel-dashboards",
                lambda: runtime.release_vercel_dashboards(
                    record.commit, kinds=["dashboard"], stack="core-factory", plan=saved_plan,
                    checkpoint=deployment_refresh, backend_verified=True, host_verified=True,
                    compatibility_verified=True,
                ),
            )
            targets = (
                target_fingerprints(saved_plan, runtime.values)
                if isinstance(saved_plan.get("groups"), dict) else {}
            )
            _complete(progress, "vercel_dashboard", {"vercel_dashboard": True}, targets)
            if _supports(runtime, "record_applied_release"):
                runtime.record_applied_release(record.commit)
            return update(
                status="ready", current_label="Core Factory Stack is live", target_url=target,
                waiting_checkpoint=None, error=None,
            )
        with tempfile.TemporaryDirectory(prefix="factory-deployment-") as temporary:
            root = Path(temporary)
            update(status="cloning", current_label=f"Checking out {record.commit_short}")
            source = progress.phase("checkout", lambda: runtime.checkout(root / "release", record.commit))
            plan = None
            saved = progress.checkpoint
            if _supports(runtime, "plan_artifacts"):
                if saved is not None and saved.wait_kind == "build" and saved.plan:
                    plan = saved.plan
                    progress.skip_phase("plan", "using saved waiting checkpoint plan")
                else:
                    plan = progress.phase("plan", lambda: runtime.plan_artifacts(record.commit, source))
            if plan is not None and _supports(runtime, "deployment_machinery_preflight"):
                progress.phase(
                    "machinery-preflight",
                    lambda: runtime.deployment_machinery_preflight(plan, record.commit),
                )

            targets: dict[str, str] = {}
            if record.dashboard_only:
                last_backend = progress.last_outcome("factory-backend")
                backend_unchanged = bool(last_backend and last_backend.get("action") == "unchanged")
                expected_backend = (
                    progress.record.previous_commit if backend_unchanged and progress.record.previous_commit
                    else record.commit
                )
                config_secret = (
                    progress.record.previous_config_secret if backend_unchanged and progress.record.previous_config_secret
                    else record.config_secret
                )
                previous = {"commit": expected_backend}
                progress.phase("backend-verify", lambda: runtime.verify_backend(expected_backend))
                runtime.use_verified_configuration(config_secret)
                # The live backend is verified now. Its commit and configuration become this job's previous_* fields,
                # so the next retry verifies the same backend at every level (ADR 0215 decision 13).
                update(backend_verified=True, previous_commit=expected_backend,
                       previous_config_secret=config_secret, current_label="Factory Backend verified")
                old_values = getattr(runtime, "_previous_values", None) or runtime.previous_configuration()
                if plan is not None and _supports(runtime, "ensure_images"):
                    if _supports(runtime, "require_free_space"):
                        progress.phase("storage-check", runtime.require_free_space)
                    update(status="building", current_label=f"Preparing artifacts ({record.commit_short})")
                    if prepared_build_refresh:
                        progress.skip_phase("images", "artifacts verified by explicit Refresh build status")
                    else:
                        _ensure_images(progress, runtime, record.commit, source, plan)
                    _record_artifacts(progress, runtime, record.commit)
                changes, targets = _compute_changes(progress, runtime, plan, record.commit, old_values)
                changes["backend"] = False
                progress.outcome("factory-backend", "unchanged", detail="verified backend retained")
            else:
                old_values = runtime.previous_configuration()
                try:
                    previous = runtime.version()
                except Exception as exc:
                    raise RevisionRefused(
                        "Refused before any Factory Host change: the running Factory Backend revision could not be "
                        f"read from /api/version ({exc}). Restore Factory Backend reachability, then resubmit {deploy_id}."
                    ) from exc
                require_running_revision(store, deploy_id, previous["commit"])
                previous_secret = runtime.snapshot(old_values)
                new_secret = runtime.snapshot(runtime.values)
                update(
                    previous_commit=previous["commit"], previous_config_secret=previous_secret,
                    config_secret=new_secret, control_plane_url=runtime.origin,
                )
                previous_source = runtime.checkout(root / "previous", previous["commit"])
                pinned_accepted = _pinned_commit_accepted(store, record.commit)
                for directory, rollback_baseline in ((source, False), (previous_source, True)):
                    if not (directory / "sandboxes/sandbox/server.py").is_file():
                        if rollback_baseline:
                            raise RuntimeError("Previous release checkout is missing the backend deployment definition.")
                        raise RuntimeError("Pinned backend deployment definition is missing.")
                    runtime.preflight_backend(
                        directory, rollback_baseline=rollback_baseline, pinned_commit_accepted=pinned_accepted,
                    )
                if _supports(runtime, "ensure_images"):
                    if _supports(runtime, "require_free_space"):
                        progress.phase("storage-check", runtime.require_free_space)
                    update(status="building", current_label=f"Preparing artifacts ({record.commit_short})")
                    if prepared_build_refresh:
                        progress.skip_phase("images", "artifacts verified by explicit Refresh build status")
                    else:
                        _ensure_images(progress, runtime, record.commit, source, plan)
                    _record_artifacts(progress, runtime, record.commit)
                changes, targets = _compute_changes(progress, runtime, plan, record.commit, old_values)

            if _supports(runtime, "reclaim_host_storage"):
                update(status="building", current_label="Reclaiming Factory Host disk space")
                progress.phase("storage-reclaim", lambda: runtime.reclaim_host_storage(record.commit))
            if _supports(runtime, "pre_pull_images"):
                if changes.get("backend"):
                    progress.phase("pre-pull", lambda: runtime.pre_pull_images(record.commit))
                else:
                    progress.skip_phase("pre-pull", "no host image changed")

            if not record.dashboard_only:
                if changes.get("backend", True):
                    update(status="draining", current_label="Waiting for backend operations to finish (up to 15 minutes)")
                    _close_gates(store, runtime, deploy_id)
                    closed = True
                    deadline = clock() + 900
                    while True:
                        active = (
                            runtime.maintenance_status()["active"]
                            if _supports(runtime, "maintenance_status")
                            else store.admission_status()["active"]
                        )
                        if not active:
                            break
                        if clock() >= deadline:
                            raise TimeoutError("Drain timed out; active operations: " + ", ".join(active.values()))
                        sleep(2)
                    update(status="backend", current_label="Deploying Factory Backend")
                    stopped = True
                    try:
                        progress.phase(
                            "factory-backend-replace",
                            lambda: _replace_backend(runtime, source, new_secret, record.commit),
                        )
                    except BaseException as exc:
                        progress.outcome("factory-backend", "failed", status="failed", detail=str(exc))
                        raise
                    backend_replaced = True
                    update(backend_verified=True, current_label="Factory Backend verified")
                    _complete(progress, "backend", changes, targets)
                else:
                    progress.phase("factory-backend-verify", lambda: runtime.verify_backend(previous["commit"]))
                    update(backend_verified=True, current_label="Factory Backend unchanged")
                    _complete(progress, "backend", changes, targets, action="unchanged", detail="inputs unchanged")

            target = getattr(runtime, "origin", None) or (
                f"https://{runtime.domain}" if getattr(runtime, "domain", None) else None
            )
            update(status="deploying", current_label="Releasing Factory Dashboard")
            if _supports(runtime, "verify_backend_dashboard_compatibility"):
                progress.phase("compatibility", runtime.verify_backend_dashboard_compatibility)
            if _supports(runtime, "verify_usage_route"):
                progress.phase("usage-route", runtime.verify_usage_route)
            host_stack_ready = True
            if closed:
                _open_gates(store, runtime, deploy_id)
                closed = False
            if _supports(runtime, "verify_usage_canary"):
                progress.phase("usage-canary", runtime.verify_usage_canary)

            if _should_run(progress, "vercel_dashboard", changes, "vercel-dashboard"):
                def release():
                    options = {
                        "kinds": ["dashboard"], "stack": "core-factory", "plan": plan or {},
                        "backend_verified": True, "host_verified": True,
                        "compatibility_verified": True,
                    }
                    vercel_checkpoint = progress.refresh_checkpoint()
                    if vercel_checkpoint is not None and vercel_checkpoint.wait_kind == "deployment":
                        options["checkpoint"] = vercel_checkpoint
                    return runtime.release_vercel_dashboards(record.commit, **options)

                progress.phase("vercel-dashboards", release)
                _complete(progress, "vercel_dashboard", changes, targets)
            else:
                progress.skip_phase("vercel-dashboards", "Vercel dashboard unchanged")
                _complete(progress, "vercel_dashboard", changes, targets, action="unchanged", detail="inputs unchanged")

            if _supports(runtime, "record_applied_release"):
                runtime.record_applied_release(record.commit)
            return update(
                status="ready",
                current_label="Core Factory Stack is live",
                target_url=target,
                waiting_checkpoint=None,
                error=None,
            )
    except WaitingForProvider as waiting:
        cp = waiting.checkpoint.touched(
            backend_verified=bool(progress.record.backend_verified),
            host_verified=host_stack_ready or bool(progress.record.backend_verified),
        )
        log(waiting.message)
        return update(
            status="waiting",
            current_label=_waiting_label(cp),
            waiting_checkpoint=cp,
            error=None,
        )
    except ProviderWaitFailed as failed:
        cp = failed.checkpoint.touched(
            backend_verified=bool(progress.record.backend_verified),
            host_verified=host_stack_ready or bool(progress.record.backend_verified),
        )
        partial = bool(host_stack_ready and progress.record.backend_verified)
        log(f"Deployment provider wait failed: {failed}")
        if closed:
            try:
                _open_gates(store, runtime, deploy_id)
                closed = False
            except Exception as reopen_exc:
                log(f"Could not reopen maintenance after provider wait failure: {reopen_exc}")
        return update(
            status="partial" if partial else "failed",
            current_label=(
                "Vercel Factory Dashboard release failed; Core Factory Stack host remains verified"
                if partial else "Core Factory Stack deployment failed"
            ),
            waiting_checkpoint=cp,
            error=str(failed),
        )
    except Exception as exc:
        log(f"Deployment failed: {exc}")
        recovery_error = None
        rollback_host = not host_stack_ready
        backend_needs_restore = bool(
            rollback_host and not record.dashboard_only and previous is not None
            and (backend_replaced or (closed and stopped and not progress.record.backend_verified))
            and changes.get("backend", True)
        )
        if backend_needs_restore:
            try:
                current = progress.record
                update(status="restoring", current_label="Restoring previous Factory Backend")
                _restore(runtime, current, previous, old_values)
                # The restored backend runs the previous commit, so the failed job must not read as running its own.
                progress.outcome("factory-backend", "unchanged", detail=f"restored {previous['commit'][:7]} after failure")
                log("Previous Factory Backend restored and verified.")
            except Exception as restore_exc:
                recovery_error = str(restore_exc)
                log(f"Restoration failed; maintenance remains closed. CLI recovery required: {restore_exc}")
        if closed and not recovery_error:
            try:
                _open_gates(store, runtime, deploy_id)
            except Exception as reopen_exc:
                recovery_error = str(reopen_exc)
        message = str(exc)
        if recovery_error:
            message += f" Recovery requires operator intervention: {recovery_error}"
        partial = bool(host_stack_ready and progress.record.backend_verified)
        return update(
            status="partial" if partial else "failed",
            current_label=(
                "Vercel Factory Dashboard release failed; Core Factory Stack host remains verified"
                if partial else "Core Factory Stack deployment failed"
            ),
            error=message,
        )
