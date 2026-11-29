"""Independent Modal Deployment Backend. Deploy explicitly; never from its own jobs."""

import os
from pathlib import Path
import sys
import time
import uuid

_EXECUTION_ROOT = str(Path(__file__).resolve().parent.parent)
if sys.path[:1] != [_EXECUTION_ROOT]:
    sys.path.insert(0, _EXECUTION_ROOT)

from fastapi import Depends, FastAPI
import modal

from sandbox.config import resolve_factory_root
from sandbox.deployments._configuration import APP_NAME, bootstrap_configuration
from sandbox.deployments._state import DeploymentClient, DeploymentState, dispatch
from sandbox.deployments._api import router, enqueue
from sandbox.deployments._pipeline import execute
from sandbox.deployments._images import image, docs_deploy_image
from sandbox.docs_deploy import docs_deploy_router, execute_docs_deploy, set_docs_deploy_dispatcher, set_docs_deploy_store
from sandbox.resources_deploy import execute_resources_deploy, resources_deploy_router
from sandbox.web import check_authentication

app = modal.App(APP_NAME)
STATE_PATH = "/root/.deployment-state"
volume = modal.Volume.from_name("factory-deployment-state-v1", create_if_missing=True)

if modal.is_local():
    config = bootstrap_configuration(resolve_factory_root())
    config["DEPLOYMENT_BACKEND_MODE"] = "1"
    secrets = [modal.Secret.from_dict(config)]
else:
    # Modal hydrates the remote definition against the locally deployed object graph.
    secrets = [modal.Secret.from_dict({})]


@app.function(image=image, secrets=secrets, volumes={STATE_PATH: volume}, max_containers=1, timeout=60)
def deployment_state_operation(operation: str, args: tuple, kwargs: dict):
    """Sole writer for job state and maintenance across Factory Backend revisions."""
    return dispatch(DeploymentState(root_dir=STATE_PATH, volume=volume), operation, args, kwargs)


def _store():
    return DeploymentClient(deployment_state_operation.remote)


@app.function(image=image, secrets=secrets, timeout=7200, max_containers=1)
def run_dashboard_deploy(deploy_id: str):
    return execute(deploy_id, _store()).model_dump()


@app.function(image=docs_deploy_image, secrets=secrets, timeout=1200, max_containers=1)
def run_docs_deploy(deploy_id: str):
    store = _store()
    if not store.claim_docs_deployment(deploy_id, uuid.uuid4().hex):
        return store.get_docs_deploy(deploy_id).model_dump()
    return execute_docs_deploy(deploy_id, store=store).model_dump()


@app.function(image=image, secrets=secrets, timeout=1800, max_containers=1)
def run_resources_deploy(deploy_id: str):
    return execute_resources_deploy(deploy_id, _store()).model_dump()


@app.function(image=image, secrets=secrets, timeout=180)
def queue_dashboard_deploy():
    return enqueue().model_dump()


web_app = FastAPI(title="Deployment Backend")
web_app.include_router(router, dependencies=[Depends(check_authentication)])
web_app.include_router(docs_deploy_router, dependencies=[Depends(check_authentication)])
web_app.include_router(resources_deploy_router, dependencies=[Depends(check_authentication)])


@web_app.get("/health")
def health():
    return {"status": "ok", "app": APP_NAME}


@app.function(image=image, secrets=secrets, timeout=180)
@modal.asgi_app()
def fastapi_app():
    set_docs_deploy_store(_store())
    set_docs_deploy_dispatcher(lambda deploy_id: run_docs_deploy.spawn(deploy_id))
    return web_app


@app.local_entrypoint()
def prepare_upgrade():
    """Drain backend activity and stop the deployed Deployment Backend before its CLI update."""
    state = DeploymentClient(modal.Function.from_name(APP_NAME, "deployment_state_operation").remote)
    for name in ("run_dashboard_deploy", "run_docs_deploy", "run_resources_deploy"):
        try:
            stats = modal.Function.from_name(APP_NAME, name).get_current_stats()
        except modal.exception.NotFoundError:
            continue
        if stats.num_running_inputs or stats.backlog:
            raise RuntimeError("Wait for deployment workers to finish before upgrading.")
    state.begin_upgrade()
    deadline = time.monotonic() + 900
    while state.admission_status()["active"]:
        if time.monotonic() >= deadline:
            state.open_admission("deployment-backend-upgrade")
            raise RuntimeError("Drain timed out; Deployment Backend was not stopped.")
        time.sleep(2)
    authority = modal.Function.from_name(APP_NAME, "deployment_state_operation")
    authority.hydrate()
    target = modal.App.lookup(APP_NAME)
    if next(iter(modal.Sandbox.list(app_id=target.app_id)), None) is not None:
        state.open_admission("deployment-backend-upgrade")
        raise RuntimeError("Move running sandboxes out of the Deployment Backend App before upgrading it.")
    target.stop()
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            stats = authority.get_current_stats()
        except modal.exception.NotFoundError:
            return
        if not stats.num_total_runners and not stats.num_running_inputs and not stats.backlog:
            return
        time.sleep(2)
    raise RuntimeError("Wait for the old deployment state authority to stop before redeploying.")


@app.local_entrypoint()
def finish_upgrade():
    """Reopen backend admission after publishing Deployment Backend's new revision."""
    state = DeploymentClient(modal.Function.from_name(APP_NAME, "deployment_state_operation").remote)
    state.open_admission("deployment-backend-upgrade")


@app.local_entrypoint()
def recover(deploy_id: str):
    """Recover an interrupted combined deployment after its worker is confirmed idle."""
    import tempfile
    from sandbox.deployments._configuration import CONFIG_KEY
    from sandbox.deployments._runtime import DeploymentRuntime
    os.environ[CONFIG_KEY] = config[CONFIG_KEY]
    worker = modal.Function.from_name(APP_NAME, "run_dashboard_deploy")
    stats = worker.get_current_stats()
    if stats.num_running_inputs or stats.backlog:
        raise RuntimeError("Deployment worker is still running or queued; wait before recovering.")
    state = DeploymentClient(modal.Function.from_name(APP_NAME, "deployment_state_operation").remote)
    record = state.get_dashboard_deploy(deploy_id)
    if record is None:
        raise ValueError("Unknown deployment ID")
    gate_owner = state.admission_status()["owner"]
    if gate_owner is None and record.status in ("ready", "partial"):
        return
    if gate_owner not in (None, deploy_id):
        raise RuntimeError("Another deployment owns maintenance.")
    def log(message):
        state.update_dashboard_deploy(deploy_id, append_logs=[message])
    runtime = None
    if record.backend_verified:
        runtime = DeploymentRuntime(log)
        runtime.verify_backend(record.commit)
        terminal = "partial"
    elif record.status in ("queued", "cloning", "building", "draining"):
        # These phases precede durable stop intent; never cancel active backend work.
        terminal = "failed"
    elif gate_owner == deploy_id and record.previous_commit and record.previous_config_secret:
        runtime = DeploymentRuntime(log, origin=record.control_plane_url, allow_stopped_backend=True)
        runtime.stop_backend()
        with tempfile.TemporaryDirectory(prefix="factory-recover-") as directory:
            source = runtime.checkout(Path(directory) / "previous", record.previous_commit)
            runtime.deploy_backend(source, record.previous_config_secret)
            runtime.verify_backend(record.previous_commit)
        terminal = "failed"
    elif gate_owner is None and record.status == "failed":
        return
    else:
        raise RuntimeError("Recovery prerequisites are missing; inspect the job before changing maintenance.")
    if gate_owner == deploy_id:
        if runtime is None:
            runtime = DeploymentRuntime(log, origin=record.control_plane_url)
        runtime.open_maintenance(deploy_id)
        state.open_admission(deploy_id)
    state.update_dashboard_deploy(deploy_id, status=terminal, current_label="Recovered through CLI",
                                 error="Interrupted deployment recovered; inspect logs before retrying.")
