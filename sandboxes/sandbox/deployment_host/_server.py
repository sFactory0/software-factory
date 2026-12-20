"""Private authenticated HTTP interface for the Factory Host Deployment Backend."""

import hashlib
import hmac
import json
import os
import re

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from sandbox import host_ssh
from sandbox.dashboard_self_deploy import DashboardDeployRecord
from sandbox.deployments._host_storage import MIN_FREE_BYTES
from sandbox.deployments._kinds import DEPLOY_KINDS
from sandbox.deployments._source import resolve_main
from sandbox.factory_reservations import ReservationConflict, ReservationLedger, deploy_kind_scope
from ._commits import (
    CommitComparisonResponse, CommitComparisons, CommitLookupNotConfigured, public_comparison,
)
from ._snapshots import SnapshotStore
from ._store import DeploymentStore

app = FastAPI(title="Factory Host Deployment Backend")
security = HTTPBasic()
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
KINDS = {kind.name for kind in DEPLOY_KINDS}
RECORD_MODELS = {kind.name: kind.record for kind in DEPLOY_KINDS}
STATUS_MODELS = {kind.name: kind.status for kind in DEPLOY_KINDS}


class EnqueueRequest(BaseModel):
    commit: str | None = None
    supersede: bool = False


class StagingEnqueueRequest(EnqueueRequest):
    with_testing_worker: bool = False


class RefreshWaitingRequest(BaseModel):
    action: Literal["build", "deployment"]


# Kinds that take submission options beyond the commit (ADR 0212).
REQUEST_MODELS = {"staging": StagingEnqueueRequest}


class ConnectionConfigRequest(BaseModel):
    host: str
    user: str
    port: int
    private_key: str = Field(repr=False)
    known_hosts: str


class CommitRefreshRequest(BaseModel):
    live_commit: str | None = Field(default=None, max_length=100)
    live_commits: dict[str, str | None] | None = None


class WorkerStatusResponse(BaseModel):
    alive: bool
    pid: str | None = None
    last_seen: str | None = None
    free_bytes: int | None = None


class DeploymentBackendStatusResponse(BaseModel):
    enabled: bool
    submissions: bool
    maintenance_owner: str | None = None
    workers: dict[str, WorkerStatusResponse]
    disk_free_bytes: int | None = None
    min_free_bytes: int
    revision: str = "unknown"
    artifact_fingerprint: str = "unknown"


_COMMIT_COMPARISONS = CommitComparisons()


def _store():
    return DeploymentStore()


def _commits():
    return _COMMIT_COMPARISONS


def _live_commits(payload: CommitRefreshRequest | None) -> dict[str, str | None]:
    """Accept the per-kind body, or the old dashboard-only `live_commit` body."""
    if payload and payload.live_commits is not None:
        unknown = set(payload.live_commits) - KINDS
        if unknown:
            raise HTTPException(422, f"Unknown deploy kinds: {', '.join(sorted(unknown))}")
        return payload.live_commits
    return {"dashboard": payload.live_commit if payload else None}


def authenticate(credentials: HTTPBasicCredentials = Depends(security)):
    username = os.environ.get("WEB_UI_USERNAME", "")
    password = os.environ.get("WEB_UI_PASSWORD", "")
    if not username or not password or not (
        hmac.compare_digest(credentials.username, username)
        and hmac.compare_digest(credentials.password, password)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials", headers={"WWW-Authenticate": "Basic"})


def _resolve_main_for_submission() -> str:
    """Pins main at submission for the Staging Factory, so the card shows the commit the job will deploy."""
    active = _store().control_status().get("active_config")
    try:
        values = SnapshotStore().get(active)
        return resolve_main(values)
    except (KeyError, ValueError, RuntimeError) as exc:
        raise HTTPException(503, f"Could not pin main for the Staging Factory: {exc}") from exc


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
    scope = deploy_kind_scope(kind)
    if scope is not None:
        try:
            ReservationLedger().check(scope=scope)
        except ReservationConflict as exc:
            raise HTTPException(409, str(exc)) from exc
    options = {"supersede": True} if bool(getattr(payload, "supersede", False)) else {}
    if kind == "staging":
        commit = commit or _resolve_main_for_submission()
        options["with_testing_worker"] = bool(getattr(payload, "with_testing_worker", False))
    try:
        return _public_record(kind, _store().enqueue(kind, commit=commit, **options))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


def _public_record(kind: str, record):
    model = RECORD_MODELS[kind].model_validate(record)
    return model.model_dump(exclude={"config_secret", "previous_config_secret"})


def _record_response(request: Request, payload: dict):
    """Serve a job record with a content ETag, so an unchanged poll returns 304 without the log body."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    etag = f'"{digest[:32]}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(content=jsonable_encoder(payload), headers={"ETag": etag})


for _kind in KINDS:
    def _install_routes(kind):
        request_model = REQUEST_MODELS.get(kind, EnqueueRequest)

        @app.post(f"/api/{kind}/deploy", status_code=202, response_model=RECORD_MODELS[kind], dependencies=[Depends(authenticate)])
        def submit(payload: request_model | None = None):
            return _enqueue(kind, payload)

        @app.get(f"/api/{kind}/deploy", response_model=STATUS_MODELS[kind], dependencies=[Depends(authenticate)])
        def latest():
            latest_record = _store().get_latest(kind)
            return {"deploy": _public_record(kind, latest_record) if latest_record else None}

        @app.get(f"/api/{kind}/deploy/{{deploy_id}}", response_model=RECORD_MODELS[kind], dependencies=[Depends(authenticate)])
        def get_job(deploy_id: str, request: Request):
            record = _store().get(kind, deploy_id)
            if record is None:
                raise HTTPException(404, "Deployment not found")
            return _record_response(request, _public_record(kind, record))

        @app.post(f"/api/{kind}/deploy/{{deploy_id}}/refresh", status_code=202,
                  response_model=RECORD_MODELS[kind], dependencies=[Depends(authenticate)])
        def refresh_waiting(deploy_id: str, payload: RefreshWaitingRequest):
            try:
                record = _store().request_refresh(kind, deploy_id, payload.action)
            except KeyError:
                raise HTTPException(404, "Deployment not found") from None
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(409, str(exc)) from exc
            return _public_record(kind, record)

    _install_routes(_kind)


@app.post("/api/dashboard/deploy/{deploy_id}/retry", status_code=202, response_model=DashboardDeployRecord, dependencies=[Depends(authenticate)])
def retry_dashboard(deploy_id: str):
    try:
        return _public_record("dashboard", _store().retry_dashboard(deploy_id))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/commits", response_model=CommitComparisonResponse, dependencies=[Depends(authenticate)])
def saved_commit_comparison():
    """Return the saved Commit Comparison. Never contacts GitHub."""
    return public_comparison(_commits().current())


@app.post("/api/commits/refresh", response_model=CommitComparisonResponse, dependencies=[Depends(authenticate)])
def refresh_commit_comparison(payload: CommitRefreshRequest | None = None):
    """Contact GitHub once, save the result, and return it. This is the only GitHub call."""
    try:
        return public_comparison(_commits().refresh(_live_commits(payload)))
    except CommitLookupNotConfigured as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/api/status", response_model=DeploymentBackendStatusResponse, dependencies=[Depends(authenticate)])
def backend_status():
    """Worker liveness and host disk space, so a stalled queue is visible before a job is submitted."""
    store = _store()
    control = store.control_status()
    workers = store.worker_status()
    alive_free = [item["free_bytes"] for item in workers.values() if item["alive"] and item["free_bytes"] is not None]
    return {
        **control,
        "workers": workers,
        "disk_free_bytes": alive_free[0] if alive_free else None,
        "min_free_bytes": MIN_FREE_BYTES,
        "revision": os.environ.get("FACTORY_REVISION", "unknown"),
        "artifact_fingerprint": os.environ.get("FACTORY_ARTIFACT_FINGERPRINT", "unknown"),
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "app": "deployment-backend",
        "revision": os.environ.get("FACTORY_REVISION", "unknown"),
        "fingerprint": os.environ.get("FACTORY_ARTIFACT_FINGERPRINT", "unknown"),
    }


@app.post("/api/config/connection", dependencies=[Depends(authenticate)])
def update_factory_host_connection(payload: ConnectionConfigRequest):
    """Replace the Factory Host SSH settings in the active snapshot, keeping every other deployment value.

    Existing jobs keep their captured ``config_id``; jobs submitted later use the new active snapshot. This is how a
    connection activated in Factory Settings reaches deployment workers without making them depend on the Factory
    Backend at execution time (ADR 0185).
    """
    from sandbox.bootstrap_config import deployment_values
    from sandbox.deployment_host._snapshots import SnapshotStore
    from ._store import DeploymentStore

    host, user = payload.host.strip(), payload.user.strip()
    if not host or not user or not 1 <= payload.port <= 65535:
        raise HTTPException(422, "The Factory Host connection is incomplete.")
    if not payload.private_key.strip() or not payload.known_hosts.strip():
        raise HTTPException(422, "The Factory Host connection is incomplete.")
    store, snapshots = DeploymentStore(), SnapshotStore()
    active = store.control_status().get("active_config")
    if not active:
        raise HTTPException(409, "Deployment configuration has not been activated")
    try:
        values = snapshots.get(active)
    except (KeyError, ValueError) as exc:
        raise HTTPException(409, "The active deployment configuration is unavailable") from exc
    for key in host_ssh.ALL_NAMES:
        values.pop(key, None)
    values.update({
        host_ssh.HOST: host,
        host_ssh.USER: user,
        host_ssh.PORT: str(payload.port),
        host_ssh.PRIVATE_KEY: payload.private_key.replace("\r\n", "\n").rstrip() + "\n",
        "FACTORY_HOST_KNOWN_HOSTS": payload.known_hosts.replace("\r\n", "\n").rstrip() + "\n",
    })
    identity = snapshots.put(deployment_values(values))
    store.activate_config(identity)
    return {"config_id": identity}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")))
