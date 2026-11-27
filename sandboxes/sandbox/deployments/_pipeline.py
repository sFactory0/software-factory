"""Backend-first deployment policy, with durable checkpoints and distinct recovery paths."""

import tempfile
import time
import uuid
from pathlib import Path

from ._runtime import DeploymentRuntime
from ._source import validate_commit


def execute(deploy_id, store, *, runtime_factory=DeploymentRuntime, clock=time.monotonic, sleep=time.sleep):
    owner = uuid.uuid4().hex
    if not store.claim_deployment(deploy_id, owner):
        return store.get_dashboard_deploy(deploy_id)
    record = store.get_dashboard_deploy(deploy_id)

    def update(**fields):
        nonlocal record
        record = store.update_dashboard_deploy(deploy_id, **fields)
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
            if record.dashboard_only:
                runtime.verify_backend(record.commit)
                runtime.use_verified_configuration(record.config_secret)
            else:
                old_values = runtime.previous_configuration()
                previous = runtime.version()
                previous_secret = runtime.snapshot(old_values)
                new_secret = runtime.snapshot(runtime.values)
                update(previous_commit=previous["commit"], previous_config_secret=previous_secret,
                       config_secret=new_secret, control_plane_url=runtime.origin)
                # Check rollback source and the pinned definition before taking the service offline.
                previous_source = runtime.checkout(root / "previous", previous["commit"])
                for directory in (source, previous_source):
                    if not (directory / "sandboxes/sandbox/function.py").is_file():
                        raise RuntimeError("Pinned backend deployment definition is missing.")
                    runtime.preflight_backend(directory)
                update(status="draining", current_label="Waiting for backend operations to finish (up to 15 minutes)")
                store.close_admission(deploy_id)
                closed = True
                deadline = clock() + 900
                while True:
                    active = store.admission_status()["active"]
                    if not active:
                        break
                    if clock() >= deadline:
                        raise TimeoutError("Drain timed out; active operations: " + ", ".join(active.values()))
                    sleep(2)
                update(status="backend", current_label="Deploying Factory Backend")
                # Persist intent first. An interrupted stop must be treated as possibly stopped.
                stopped = True
                runtime.stop_backend()
                runtime.deploy_backend(source, new_secret)
                runtime.verify_backend(record.commit)
                update(backend_verified=True, current_label="Factory Backend verified")
                store.open_admission(deploy_id)
                closed = False
            update(status="deploying", current_label="Deploying Factory Dashboard")
            target = runtime.deploy_dashboard(source, record.commit)
            return update(status="ready", current_label="Factory Backend and Factory Dashboard are live",
                          target_url=target, error=None)
    except Exception as exc:
        log(f"Deployment failed: {exc}")
        recovery_error = None
        if closed and stopped and not record.backend_verified:
            try:
                update(status="restoring", current_label="Restoring previous Factory Backend")
                # Stop any partially deployed revision before restoring the sole state writer.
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
                store.open_admission(deploy_id)
            except Exception as reopen_exc:
                recovery_error = str(reopen_exc)
        message = str(exc)
        if recovery_error:
            message += f" Recovery requires operator intervention: {recovery_error}"
        return update(status="partial" if record.backend_verified else "failed",
                      current_label="Dashboard deployment failed; backend remains verified" if record.backend_verified
                                    else "Deployment failed", error=message)
