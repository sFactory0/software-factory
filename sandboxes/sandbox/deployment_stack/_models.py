"""Wire contracts for the Core Deployment Stack deployment routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from sandbox.deployments._progress import WaitingCheckpoint


class DeploymentStackRun(BaseModel):
    run_id: str
    status: Literal["running", "waiting", "ready", "failed", "partial"]
    commit: str
    commit_short: str
    current_label: str
    error: str | None = None
    logs: list[str] = Field(default_factory=list)
    started_at: str
    updated_at: str
    host_verified: bool = False
    vercel_verified: bool = False
    release_version: str | None = None
    deployer_input_fingerprint: str | None = None
    waiting_checkpoint: WaitingCheckpoint | None = None

    @model_validator(mode="after")
    def _waiting_requires_checkpoint(self):
        if self.status == "waiting" and self.waiting_checkpoint is None:
            raise ValueError("A waiting Core Deployment Stack run requires a waiting_checkpoint.")
        return self


class DeploymentStackStatus(BaseModel):
    available: bool
    configured: bool
    running_backend_commit: str | None = None
    running_backend_fingerprint: str | None = None
    running_dashboard_commit: str | None = None
    running_dashboard_fingerprint: str | None = None
    target_commit: str | None = None
    deployment_channel: str = "source"
    target_release_version: str | None = None
    active_run: DeploymentStackRun | None = None
    latest_run: DeploymentStackRun | None = None
    blocked_reasons: list[str] = Field(default_factory=list)


class DeploymentStackConflict(RuntimeError):
    """The action cannot start because another deployment is active or the state forbids it."""


class DeploymentStackUnavailable(RuntimeError):
    """The Core Deployment Stack action is unavailable on this backend or host."""
