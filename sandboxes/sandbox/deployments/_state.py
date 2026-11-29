"""One serialized writer for deployment jobs, execution claims, and maintenance admission."""


from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from sandbox._deploy_state import ACTIVE_DEPLOY_STATUSES, is_stale_active_deploy, list_deploy_jobs_unlocked
from sandbox._json_volume_store import JsonVolumeStore
from sandbox.dashboard_self_deploy import DashboardDeployConflictError, DashboardDeployRecord, DashboardDeployStateMixin
from sandbox.docs_deploy import DocsDeployConflictError, DocsDeployRecord, DocsDeployStateMixin
from sandbox.resources_deploy import ResourcesDeployConflictError, ResourcesDeployRecord, ResourcesDeployStateMixin


class AdmissionState(BaseModel):
    owner: str | None = None
    active: dict[str, str] = Field(default_factory=dict)
    claims: dict[str, str] = Field(default_factory=dict)


class DeploymentState(
    JsonVolumeStore,
    DashboardDeployStateMixin,
    DocsDeployStateMixin,
    ResourcesDeployStateMixin,
):
    """Only Deployment Backend's state function mounts this store's dedicated Volume."""

    def __init__(self, root_dir: Path | str | None = None, volume: Any | None = None) -> None:
        super().__init__(
            root_dir=root_dir,
            volume=volume,
            default_mount_path="/root/.deployment-state",
            default_local_dir=Path.home() / ".modal" / "deployment-state",
            default_volume_name="factory-deployment-state-v1",
        )

    def _admission(self):
        return self._read_model_file(self.root_dir / "admission.json", AdmissionState) or AdmissionState()

    def _save_admission(self, state):
        self._write_model_file(self.root_dir / "admission.json", state)
        self._commit_volume()

    def admit(self, token: str, label: str, *, parent=None):
        state = self._admission()
        if token in state.active:
            return
        if state.owner and parent not in state.active:
            raise RuntimeError("Factory Backend maintenance is in progress.")
        state.active[token] = label
        self._save_admission(state)

    def start_activity(self, token, label):
        # A retried input may arrive after its original attempt released admission.
        # Re-admit it only while the gate is open; never run an untracked retry.
        self.admit(token, label)

    def release(self, token):
        state = self._admission()
        state.active.pop(token, None)
        self._save_admission(state)

    def close_admission(self, owner):
        state = self._admission()
        if state.owner not in (None, owner):
            raise RuntimeError(f"Maintenance is owned by deployment {state.owner}.")
        state.owner = owner
        self._save_admission(state)
        return state.active

    def open_admission(self, owner):
        state = self._admission()
        if state.owner != owner:
            raise RuntimeError("Cannot release another deployment's maintenance window.")
        state.owner = None
        self._save_admission(state)

    def admission_status(self):
        return self._admission().model_dump()

    def claim_deployment(self, deploy_id, owner):
        record = self.get_dashboard_deploy(deploy_id)
        state = self._admission()
        if record is None or record.status != "queued" or deploy_id in state.claims:
            return False
        state.claims[deploy_id] = owner
        self._save_admission(state)
        return True

    def claim_docs_deployment(self, deploy_id, owner):
        record = self.get_docs_deploy(deploy_id)
        state = self._admission()
        if record is None or record.status != "queued" or deploy_id in state.claims:
            return False
        state.claims[deploy_id] = owner
        self._save_admission(state)
        return True

    def claim_resources_deployment(self, deploy_id, owner):
        record = self.get_resources_deploy(deploy_id)
        state = self._admission()
        if record is None or record.status != "queued" or deploy_id in state.claims:
            return False
        state.claims[deploy_id] = owner
        self._save_admission(state)
        return True

    def fail_dispatch(self, deploy_id):
        record = self.get_dashboard_deploy(deploy_id)
        if deploy_id in self._admission().claims or record.status != "queued":
            return record
        return self.update_dashboard_deploy(deploy_id, status="failed", error="Worker could not be dispatched")

    def fail_resources_dispatch(self, deploy_id):
        record = self.get_resources_deploy(deploy_id)
        if deploy_id in self._admission().claims or record is None or record.status != "queued":
            return record
        return self.update_resources_deploy(deploy_id, status="failed", error="Worker could not be dispatched")

    def create_docs_deploy(self):
        if self._admission().owner == "deployment-backend-upgrade":
            raise DocsDeployConflictError("Deployment Backend is being upgraded.")
        return super().create_docs_deploy()

    def create_resources_deploy(self):
        if self._admission().owner == "deployment-backend-upgrade":
            raise ResourcesDeployConflictError("Deployment Backend is being upgraded.")
        for rec in list_deploy_jobs_unlocked(self, "dashboard-deploys", DashboardDeployRecord):
            if rec.status not in ("ready", "failed", "partial"):
                raise ResourcesDeployConflictError(
                    f"Factory Dashboard deployment '{rec.deploy_id}' is still {rec.status}; "
                    "wait for it to finish before deploying Resources Dashboard."
                )
        return super().create_resources_deploy()

    def begin_upgrade(self):
        for directory, model in (
            ("dashboard-deploys", DashboardDeployRecord),
            ("docs-deploys", DocsDeployRecord),
            ("resources-deploys", ResourcesDeployRecord),
        ):
            for record in list_deploy_jobs_unlocked(self, directory, model):
                if record.status not in ("ready", "failed", "partial") and not (
                    directory in ("docs-deploys", "resources-deploys") and is_stale_active_deploy(record)
                ):
                    raise RuntimeError(f"Wait for deployment {record.deploy_id} before upgrading Deployment Backend.")
        return self.close_admission("deployment-backend-upgrade")

    def create_dashboard_deploy(self, target="apex", *, control_plane_url=None):
        state = self._admission()
        if state.owner:
            raise DashboardDeployConflictError(f"Maintenance remains owned by deployment {state.owner}; recover it first.")
        for rec in list_deploy_jobs_unlocked(self, "dashboard-deploys", DashboardDeployRecord):
            if rec.status not in ("ready", "failed", "partial"):
                raise DashboardDeployConflictError(f"Deployment '{rec.deploy_id}' is still {rec.status}; no automatic stale takeover.")
        for rec in list_deploy_jobs_unlocked(self, "resources-deploys", ResourcesDeployRecord):
            if rec.status in ACTIVE_DEPLOY_STATUSES and not is_stale_active_deploy(rec):
                raise DashboardDeployConflictError(
                    f"Resources Dashboard deployment '{rec.deploy_id}' is still {rec.status}; "
                    "wait for it to finish before deploying Factory Dashboard."
                )
        return super().create_dashboard_deploy(target, control_plane_url=control_plane_url)

    def retry_dashboard(self, deploy_id):
        previous = self.get_dashboard_deploy(deploy_id)
        latest = self.get_latest_dashboard_deploy()
        if previous is None or previous.status != "partial" or not previous.backend_verified:
            raise ValueError("Only a partial deployment with a verified backend supports dashboard-only retry.")
        if latest.deploy_id != previous.deploy_id:
            raise ValueError("A newer deployment superseded this retry.")
        created = self.create_dashboard_deploy(control_plane_url=previous.control_plane_url)
        return self.update_dashboard_deploy(created.deploy_id, commit=previous.commit,
            commit_short=previous.commit_short, backend_verified=True, dashboard_only=True,
            config_secret=previous.config_secret, retry_of=previous.deploy_id)


_OPERATIONS = {
    "admit", "start_activity", "release", "close_admission", "open_admission", "admission_status", "claim_deployment",
    "create_dashboard_deploy", "update_dashboard_deploy", "get_dashboard_deploy", "get_latest_dashboard_deploy",
    "retry_dashboard", "create_docs_deploy", "get_docs_deploy", "get_latest_docs_deploy", "update_docs_deploy",
    "claim_docs_deployment", "create_resources_deploy", "get_resources_deploy", "get_latest_resources_deploy",
    "update_resources_deploy", "claim_resources_deployment", "fail_resources_dispatch", "begin_upgrade", "fail_dispatch",
}


def dispatch(store: DeploymentState, operation: str, args: tuple, kwargs: dict):
    if operation not in _OPERATIONS:
        raise ValueError(f"Unsupported deployment operation: {operation}")
    with store._lock:
        store._reload_volume()
        return getattr(store, operation)(*args, **kwargs)


class DeploymentClient:
    def __init__(self, send):
        self._send = send

    def __getattr__(self, name):
        if name not in _OPERATIONS:
            raise AttributeError(name)
        return lambda *args, **kwargs: self._send(name, args, kwargs)
