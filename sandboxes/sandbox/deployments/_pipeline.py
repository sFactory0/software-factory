"""Selective backend-first deployment policy, with checkpoints and recorded phase/component outcomes."""

from __future__ import annotations

from pathlib import Path
import tempfile
import threading
import time
import uuid

from ._coordinator import running_revision
from ._progress import DeploymentProgress
from ._runtime import DeploymentRuntime
from ._runtime_ops import target_fingerprints
from ._source import validate_commit

_COMPONENTS = {
    "backend": "factory-backend",
    "dashboard_web": "factory-dashboard-web",
    "deployer_web": "deployment-dashboard-fallback",
    "vercel_dashboard": "vercel-dashboard",
    "vercel_deployer": "vercel-deployer",
}


def _supports(runtime, name: str) -> bool:
    return callable(getattr(type(runtime), name, None))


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
        targets = target_fingerprints(plan, runtime.values)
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
        changes = {key: True for key in _COMPONENTS}
    return changes, targets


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


def _replace_backend(runtime, source: Path, new_secret: str, commit: str) -> None:
    runtime.stop_backend()
    runtime.deploy_backend(source, new_secret)
    runtime.verify_backend(commit)


def _post_backend(progress, runtime, store, deploy_id, record, source, changes, targets, update) -> str | None:
    update(status="deploying", current_label="Deploying Factory Dashboard")
    target = getattr(runtime, "origin", None) or (
        f"https://{runtime.domain}" if getattr(runtime, "domain", None) else None
    )
    vercel_kinds = [
        kind for kind, key in (("dashboard", "vercel_dashboard"), ("deployer", "vercel_deployer"))
        if _should_run(progress, key, changes, f"vercel-{kind}")
    ]
    has_release = _supports(runtime, "release_vercel_dashboards")
    errors: dict[str, BaseException | None] = {"vercel": None, "host": None}

    def run_vercel():
        try:
            if not has_release:
                return
            if vercel_kinds:
                kwargs = {} if len(vercel_kinds) == 2 else {"kinds": vercel_kinds}
                progress.phase(
                    "vercel-dashboards",
                    lambda: runtime.release_vercel_dashboards(record.commit, **kwargs),
                )
                for kind in ("dashboard", "deployer"):
                    key = f"vercel_{kind}"
                    if kind in vercel_kinds:
                        _complete(progress, key, changes, targets)
                    else:
                        _complete(progress, key, changes, targets, action="unchanged", detail="inputs unchanged")
            else:
                progress.skip_phase("vercel-dashboards", "Vercel dashboards unchanged")
                for kind in ("dashboard", "deployer"):
                    key = f"vercel_{kind}"
                    last = progress.last_outcome(f"vercel-{kind}")
                    if not (last and last.get("status") == "passed" and last.get("action") == "unchanged"):
                        _complete(progress, key, changes, targets, action="unchanged", detail="inputs unchanged")
        except BaseException as exc:
            errors["vercel"] = exc
            for kind in vercel_kinds:
                progress.outcome(f"vercel-{kind}", "failed", status="failed", detail=str(exc))

    thread = threading.Thread(target=run_vercel, name="vercel-release", daemon=False) if has_release else None
    if thread:
        thread.start()
    current_component = None
    try:
        current_component = "factory-dashboard-web"
        if _should_run(progress, "dashboard_web", changes, current_component):
            result = progress.phase(
                "factory-dashboard-host",
                lambda: runtime.deploy_dashboard(source, record.commit),
            )
            if result:
                target = result
            _complete(progress, "dashboard_web", changes, targets)
        else:
            progress.skip_phase("factory-dashboard-host", "Factory Dashboard inputs unchanged")
            _complete(progress, "dashboard_web", changes, targets, action="unchanged", detail="inputs unchanged")

        if _supports(runtime, "deploy_deployer_fallback"):
            current_component = "deployment-dashboard-fallback"
            if _should_run(progress, "deployer_web", changes, current_component):
                progress.phase(
                    "deployment-dashboard-host",
                    lambda: runtime.deploy_deployer_fallback(source, record.commit),
                )
                _complete(progress, "deployer_web", changes, targets)
            else:
                progress.skip_phase("deployment-dashboard-host", "Deployment Dashboard inputs unchanged")
                _complete(progress, "deployer_web", changes, targets, action="unchanged", detail="inputs unchanged")
    except BaseException as exc:
        errors["host"] = exc
        if current_component:
            progress.outcome(current_component, "failed", status="failed", detail=str(exc))
    finally:
        if thread:
            thread.join()
    if errors["host"]:
        raise errors["host"]
    if errors["vercel"]:
        raise errors["vercel"]
    return target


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
    runtime = None
    try:
        runtime = runtime_factory(log)
        validate_commit(record.commit)
        with tempfile.TemporaryDirectory(prefix="factory-deployment-") as temporary:
            root = Path(temporary)
            update(status="cloning", current_label=f"Checking out {record.commit_short}")
            source = progress.phase("checkout", lambda: runtime.checkout(root / "release", record.commit))
            plan = None
            if _supports(runtime, "plan_artifacts"):
                plan = progress.phase("plan", lambda: runtime.plan_artifacts(record.commit, source))
            if _supports(runtime, "coordinator_needs_handoff") and plan is not None:
                needs_handoff = runtime.coordinator_needs_handoff(record.commit, plan)
            else:
                needs_handoff = running_revision() != record.commit
            if needs_handoff:
                if plan is not None and _supports(runtime, "ensure_images"):
                    progress.phase("images", lambda: runtime.ensure_images(record.commit, source, plan))
                    _record_artifacts(progress, runtime, record.commit)
                progress.outcome(
                    "deployment-backend", "updated",
                    fingerprint=(plan or {}).get("groups", {}).get("deployment-backend"),
                    detail="handoff requested",
                )
                if plan is not None:
                    return runtime.hand_off_coordinator(store, deploy_id, record, source, plan=plan)
                return runtime.hand_off_coordinator(store, deploy_id, record, source)
            progress.outcome(
                "deployment-backend", "unchanged",
                fingerprint=(plan or {}).get("groups", {}).get("deployment-backend"),
                detail="coordinator inputs match",
            )

            previous = None
            old_values: dict[str, str] = {}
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
                progress.phase("backend-verify", lambda: runtime.verify_backend(expected_backend))
                runtime.use_verified_configuration(config_secret)
                old_values = getattr(runtime, "_previous_values", None) or runtime.previous_configuration()
                if plan is not None and _supports(runtime, "ensure_images"):
                    if _supports(runtime, "require_free_space"):
                        progress.phase("storage-check", runtime.require_free_space)
                    update(status="building", current_label=f"Preparing artifacts ({record.commit_short})")
                    progress.phase("images", lambda: runtime.ensure_images(record.commit, source, plan))
                    _record_artifacts(progress, runtime, record.commit)
                changes, targets = _compute_changes(progress, runtime, plan, record.commit, old_values)
                changes["backend"] = False
                progress.outcome("factory-backend", "unchanged", detail="verified backend retained")
            else:
                old_values = runtime.previous_configuration()
                previous = runtime.version()
                previous_secret = runtime.snapshot(old_values)
                new_secret = runtime.snapshot(runtime.values)
                update(
                    previous_commit=previous["commit"], previous_config_secret=previous_secret,
                    config_secret=new_secret, control_plane_url=runtime.origin,
                )
                previous_source = runtime.checkout(root / "previous", previous["commit"])
                for directory in (source, previous_source):
                    if not (directory / "sandboxes/sandbox/server.py").is_file():
                        raise RuntimeError("Pinned backend deployment definition is missing.")
                    runtime.preflight_backend(directory)
                if _supports(runtime, "ensure_images"):
                    if _supports(runtime, "require_free_space"):
                        progress.phase("storage-check", runtime.require_free_space)
                    update(status="building", current_label=f"Preparing artifacts ({record.commit_short})")
                    if plan is not None:
                        progress.phase("images", lambda: runtime.ensure_images(record.commit, source, plan))
                    else:
                        progress.phase("images", lambda: runtime.ensure_images(record.commit, source))
                    _record_artifacts(progress, runtime, record.commit)
                changes, targets = _compute_changes(progress, runtime, plan, record.commit, old_values)

            if _supports(runtime, "reclaim_host_storage"):
                update(status="building", current_label="Reclaiming Factory Host disk space")
                progress.phase("storage-reclaim", lambda: runtime.reclaim_host_storage(record.commit))
            if _supports(runtime, "pre_pull_images"):
                if any(changes.get(key) for key in ("backend", "dashboard_web", "deployer_web")):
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
                    update(backend_verified=True, current_label="Factory Backend verified")
                    _complete(progress, "backend", changes, targets)
                    _open_gates(store, runtime, deploy_id)
                    closed = False
                else:
                    progress.phase("factory-backend-verify", lambda: runtime.verify_backend(previous["commit"]))
                    update(backend_verified=True, current_label="Factory Backend unchanged")
                    _complete(progress, "backend", changes, targets, action="unchanged", detail="inputs unchanged")

            target = _post_backend(progress, runtime, store, deploy_id, record, source, changes, targets, update)
            return update(
                status="ready",
                current_label="Factory Backend and Factory Dashboard are live",
                target_url=target,
                error=None,
            )
    except Exception as exc:
        log(f"Deployment failed: {exc}")
        recovery_error = None
        if closed and stopped and not progress.record.backend_verified:
            try:
                current = progress.record
                update(status="restoring", current_label="Restoring previous Factory Backend")
                runtime.stop_backend()
                with tempfile.TemporaryDirectory(prefix="factory-restore-") as temporary:
                    previous_source = runtime.checkout(Path(temporary) / "previous", current.previous_commit)
                    runtime.deploy_backend(previous_source, current.previous_config_secret)
                    runtime.verify_backend(current.previous_commit)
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
        return update(
            status="partial" if progress.record.backend_verified else "failed",
            current_label=(
                "Dashboard deployment failed; backend remains verified"
                if progress.record.backend_verified
                else "Deployment failed"
            ),
            error=message,
        )
