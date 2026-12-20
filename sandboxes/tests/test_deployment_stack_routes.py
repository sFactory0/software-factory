"""HTTP routes for the Core Deployment Stack settings section."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.deployment_stack._models import (
    DeploymentStackConflict,
    DeploymentStackRun,
    DeploymentStackStatus,
    DeploymentStackUnavailable,
)
from sandbox.deployment_stack._routes import create_router

COMMIT = "a" * 40
RUN = DeploymentStackRun(
    run_id="stack-1", status="running", commit=COMMIT, commit_short=COMMIT[:7],
    current_label="Deploying", started_at="now", updated_at="now",
)


class Service:
    def __init__(self, *, conflict=False, unavailable=None):
        self.conflict = conflict
        self.unavailable = unavailable
        self.started: list[tuple[str | None, bool]] = []
        self.retried: list[str] = []
        self.refreshed: list[tuple[str, str]] = []

    def status(self):
        return DeploymentStackStatus(
            available=True, configured=True, running_backend_commit="b" * 40,
            target_commit=COMMIT, latest_run=RUN, blocked_reasons=[],
        )

    def start(self, commit=None, *, supersede=False):
        if self.unavailable:
            raise DeploymentStackUnavailable(self.unavailable)
        if self.conflict:
            raise DeploymentStackConflict("A Core Deployment Stack deployment is already running.")
        if commit == "bad":
            raise ValueError("An immutable full Git commit is required.")
        self.started.append((commit, supersede))
        return RUN

    def retry(self, run_id):
        self.retried.append(run_id)
        return RUN

    def refresh(self, run_id, action):
        self.refreshed.append((run_id, action))
        return RUN


def _client(service):
    app = FastAPI()
    app.include_router(create_router(service_factory=lambda: service))
    return TestClient(app)


def test_status_deploy_and_retry_routes():
    service = Service()
    client = _client(service)
    status = client.get("/api/deployment-stack")
    assert status.status_code == 200
    assert status.json()["running_backend_commit"] == "b" * 40
    response = client.post("/api/deployment-stack/deploy")
    assert response.status_code == 202
    assert response.json()["run_id"] == "stack-1"
    assert service.started == [(None, False)]
    superseding = client.post("/api/deployment-stack/deploy", json={"supersede": True})
    assert superseding.status_code == 202
    assert service.started[-1] == (None, True)
    retry = client.post("/api/deployment-stack/stack-1/retry")
    assert retry.status_code == 202
    assert service.retried == ["stack-1"]
    refresh = client.post("/api/deployment-stack/stack-1/refresh", json={"action": "build"})
    assert refresh.status_code == 202
    assert service.refreshed == [("stack-1", "build")]
    invalid_refresh = client.post("/api/deployment-stack/stack-1/refresh", json={"action": "other"})
    assert invalid_refresh.status_code == 422


def test_deploy_conflict_unavailable_and_validation_map_to_http_statuses():
    conflict = _client(Service(conflict=True))
    assert conflict.post("/api/deployment-stack/deploy").status_code == 409
    unavailable = _client(Service(unavailable="Save the Factory Host connection first."))
    assert unavailable.post("/api/deployment-stack/deploy").status_code == 503
    invalid = _client(Service())
    response = invalid.post("/api/deployment-stack/deploy", json={"commit": "bad"})
    assert response.status_code == 422
