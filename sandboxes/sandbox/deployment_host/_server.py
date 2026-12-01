"""Private authenticated HTTP interface for the Factory Host Deployment Backend."""

import hmac
import os
import re

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from sandbox.dashboard_self_deploy import DashboardDeployRecord, DashboardDeployStatusResponse
from sandbox.docs_deploy import DocsDeployRecord, DocsDeployStatusResponse
from sandbox.resources_deploy import ResourcesDeployRecord, ResourcesDeployStatusResponse
from ._commits import CommitComparison, CommitComparisons, CommitLookupNotConfigured
from ._store import DeploymentStore

app = FastAPI(title="Factory Host Deployment Backend")
security = HTTPBasic()
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
KINDS = {"dashboard", "resources", "docs"}
RECORD_MODELS = {"dashboard": DashboardDeployRecord, "resources": ResourcesDeployRecord, "docs": DocsDeployRecord}
STATUS_MODELS = {"dashboard": DashboardDeployStatusResponse, "resources": ResourcesDeployStatusResponse, "docs": DocsDeployStatusResponse}


class EnqueueRequest(BaseModel):
    commit: str | None = None


class CommitRefreshRequest(BaseModel):
    live_commit: str | None = Field(default=None, max_length=100)


_COMMIT_COMPARISONS = CommitComparisons()


def _store():
    return DeploymentStore()


def _commits():
    return _COMMIT_COMPARISONS


def authenticate(credentials: HTTPBasicCredentials = Depends(security)):
    username = os.environ.get("WEB_UI_USERNAME", "")
    password = os.environ.get("WEB_UI_PASSWORD", "")
    if not username or not password or not (
        hmac.compare_digest(credentials.username, username)
        and hmac.compare_digest(credentials.password, password)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials", headers={"WWW-Authenticate": "Basic"})


def _enqueue(kind: str, payload: EnqueueRequest | None):
    commit = payload.commit if payload else None
    if commit is not None and not COMMIT_RE.fullmatch(commit):
        raise HTTPException(422, "commit must be a full 40-character hexadecimal revision")
    control = _store().control_status()
    if not control.get("submissions", True):
        raise HTTPException(503, "Deployment submissions are paused")
    if not control.get("active_config"):
        raise HTTPException(503, "Deployment configuration has not been activated")
    if any(job.recovery_required for job in _store().list_jobs(kind) if job.status not in {"ready", "failed"}):
        raise HTTPException(409, "An interrupted deployment requires operator recovery")
    try:
        return _public_record(kind, _store().enqueue(kind, commit=commit))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


def _public_record(kind: str, record):
    model = RECORD_MODELS[kind].model_validate(record)
    return model.model_dump(exclude={"config_secret", "previous_config_secret"})


for _kind in KINDS:
    def _install_routes(kind):
        @app.post(f"/api/{kind}/deploy", status_code=202, response_model=RECORD_MODELS[kind], dependencies=[Depends(authenticate)])
        def submit(payload: EnqueueRequest | None = None):
            return _enqueue(kind, payload)

        @app.get(f"/api/{kind}/deploy", response_model=STATUS_MODELS[kind], dependencies=[Depends(authenticate)])
        def latest():
            latest_record = _store().get_latest(kind)
            return {"deploy": _public_record(kind, latest_record) if latest_record else None}

        @app.get(f"/api/{kind}/deploy/{{deploy_id}}", response_model=RECORD_MODELS[kind], dependencies=[Depends(authenticate)])
        def get_job(deploy_id: str):
            record = _store().get(kind, deploy_id)
            if record is None:
                raise HTTPException(404, "Deployment not found")
            return _public_record(kind, record)

    _install_routes(_kind)


@app.post("/api/dashboard/deploy/{deploy_id}/retry", status_code=202, response_model=DashboardDeployRecord, dependencies=[Depends(authenticate)])
def retry_dashboard(deploy_id: str):
    try:
        return _public_record("dashboard", _store().retry_dashboard(deploy_id))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/commits", response_model=CommitComparison, dependencies=[Depends(authenticate)])
def saved_commit_comparison():
    """Return the saved Commit Comparison. Never contacts GitHub."""
    return _commits().current()


@app.post("/api/commits/refresh", response_model=CommitComparison, dependencies=[Depends(authenticate)])
def refresh_commit_comparison(payload: CommitRefreshRequest | None = None):
    """Contact GitHub once, save the result, and return it. This is the only GitHub call."""
    try:
        return _commits().refresh(payload.live_commit if payload else None)
    except CommitLookupNotConfigured as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/health")
def health():
    return {"status": "ok", "app": "deployment-backend"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")))
