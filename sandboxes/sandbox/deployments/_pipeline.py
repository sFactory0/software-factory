"""Backend-first deployment policy, with durable checkpoints and distinct recovery paths."""

from pathlib import Path
import tempfile
import time
import uuid

from ._coordinator import running_revision
from ._runtime import DeploymentRuntime
from ._source import validate_commit


def _close_gates(store, runtime, deploy_id: str) -> None:
    store.close_admission(deploy_id)
    if hasattr(runtime, "close_maintenance"):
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
    if hasattr(runtime, "open_maintenance"):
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


def _reclaim_host_storage(runtime, commit: str, update) -> None:
    """Free old image tags before maintenance or a dashboard-only retry can pull."""
    if not hasattr(runtime, "reclaim_host_storage"):
        return
    update(status="building", current_label="Reclaiming Factory Host disk space")
    runtime.reclaim_host_storage(commit)


def execute(deploy_id, store, *, runtime_factory=DeploymentRuntime, clock=time.monotonic, sleep=time.sleep):
    owner = uuid.uuid4().hex
    if not store.jobs("dashboard").claim(deploy_id, owner):
        return store.jobs("dashboard").get(deploy_id)
    record = store.jobs("dashboard").get(deploy_id)

    def update(**fields):
        nonlocal record
        record = store.jobs("dashboard").update(deploy_id, **fields)
        return record

    def log(message):
        update(append_logs=[message])

    closed = False
    stopped = False
    runtime = None
    try:
        runtime = runtime_factory(log)
        validate_commit(record.commit)
        with tempfile.TemporaryDirectory(prefix="factory-deployment-") as temporary:
            root = Path(temporary)
            update(status="cloning", current_label=f"Checking out {record.commit_short}")
            source = runtime.checkout(root / "release", record.commit)
            if running_revision() != record.commit:
                # The running Deployment Backend cannot replace itself: hand the pinned revision to the host (ADR 0215).
                return runtime.hand_off_coordinator(store, deploy_id, record, source)
            if record.dashboard_only:
                runtime.verify_backend(record.commit)
                runtime.use_verified_configuration(record.config_secret)
                _reclaim_host_storage(runtime, record.commit, update)
            else:
                old_values = runtime.previous_configuration()
                previous = runtime.version()
                previous_secret = runtime.snapshot(old_values)
                new_secret = runtime.snapshot(runtime.values)
                update(
                    previous_commit=previous["commit"],
                    previous_config_secret=previous_secret,
                    config_secret=new_secret,
                    control_plane_url=runtime.origin,
                )
                previous_source = runtime.checkout(root / "previous", previous["commit"])
                for directory in (source, previous_source):
                    if not (directory / "sandboxes/sandbox/server.py").is_file():
                        raise RuntimeError("Pinned backend deployment definition is missing.")
                    runtime.preflight_backend(directory)
                if hasattr(runtime, "ensure_images"):
                    if hasattr(runtime, "require_free_space"):
                        runtime.require_free_space()
                    update(status="building", current_label=f"Preparing GHCR and environment images ({record.commit_short})")
                    runtime.ensure_images(record.commit, source)
                _reclaim_host_storage(runtime, record.commit, update)
                update(status="draining", current_label="Waiting for backend operations to finish (up to 15 minutes)")
                _close_gates(store, runtime, deploy_id)
                closed = True
                deadline = clock() + 900
                while True:
                    active = (
                        runtime.maintenance_status()["active"]
                        if hasattr(runtime, "maintenance_status")
                        else store.admission_status()["active"]
                    )
                    if not active:
                        break
                    if clock() >= deadline:
                        raise TimeoutError("Drain timed out; active operations: " + ", ".join(active.values()))
                    sleep(2)
                update(status="backend", current_label="Deploying Factory Backend")
                stopped = True
                runtime.stop_backend()
                runtime.deploy_backend(source, new_secret)
                runtime.verify_backend(record.commit)
                update(backend_verified=True, current_label="Factory Backend verified")
                _open_gates(store, runtime, deploy_id)
                closed = False
            update(status="deploying", current_label="Deploying Factory Dashboard")
            target = runtime.deploy_dashboard(source, record.commit)
            if hasattr(runtime, "release_vercel_dashboards"):
                update(status="deploying", current_label=f"Releasing Vercel Dashboards ({record.commit_short})")
                runtime.release_vercel_dashboards(record.commit)
            if hasattr(runtime, "deploy_deployer_fallback"):
                update(status="deploying", current_label=f"Replacing the Deployment Dashboard fallback ({record.commit_short})")
                runtime.deploy_deployer_fallback(source, record.commit)
            return update(
                status="ready",
                current_label="Factory Backend and Factory Dashboard are live",
                target_url=target,
                error=None,
            )
    except Exception as exc:
        log(f"Deployment failed: {exc}")
        recovery_error = None
        if closed and stopped and not record.backend_verified:
            try:
                update(status="restoring", current_label="Restoring previous Factory Backend")
                runtime.stop_backend()
                with tempfile.TemporaryDirectory(prefix="factory-restore-") as temporary:
                    previous_source = runtime.checkout(Path(temporary) / "previous", record.previous_commit)
                    runtime.deploy_backend(previous_source, record.previous_config_secret)
                    runtime.verify_backend(record.previous_commit)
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
            status="partial" if record.backend_verified else "failed",
            current_label=(
                "Dashboard deployment failed; backend remains verified"
                if record.backend_verified
                else "Deployment failed"
            ),
            error=message,
        )
