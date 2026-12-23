"""Local Pydantic contracts matching the deployment records without Modal imports."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sandbox.dashboard_self_deploy import ArtifactProvenance, ComponentOutcome, PhaseTiming, WaitingCheckpoint


class StoredRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["dashboard", "resources", "docs", "staging"]
    deploy_id: str
    status: str
    current_label: str
    target_url: str | None = None
    commit: str | None = None
    commit_short: str | None = None
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    config_secret: str | None = None
    recovery_required: bool = False
    recovery_command: str | None = None
    created_at: str
    updated_at: str
    config_id: str | None = None
    claimed_by: str | None = None
    recovery_outcome: str | None = None
    phase_timings: list[PhaseTiming] = Field(default_factory=list)
    component_outcomes: list[ComponentOutcome] = Field(default_factory=list)
    artifacts: list[ArtifactProvenance] = Field(default_factory=list)
    waiting_checkpoint: WaitingCheckpoint | None = None

    @model_validator(mode="after")
    def _waiting_requires_checkpoint(self):
        if self.status == "waiting" and self.waiting_checkpoint is None:
            raise ValueError("A waiting deployment requires a waiting_checkpoint.")
        return self


class DashboardRecord(StoredRecord):
    kind: Literal["dashboard"] = "dashboard"
    status: Literal["queued", "cloning", "building", "waiting", "draining", "backend", "restoring", "deploying", "ready", "failed", "partial"] = "queued"
    target: Literal["apex"] = "apex"
    previous_commit: str | None = None
    previous_config_secret: str | None = None
    backend_verified: bool = False
    dashboard_only: bool = False
    retry_of: str | None = None
    control_plane_url: str | None = None


class ResourcesRecord(StoredRecord):
    kind: Literal["resources"] = "resources"
    status: Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"] = "queued"


class DocsRecord(StoredRecord):
    kind: Literal["docs"] = "docs"
    status: Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"] = "queued"
    project_name: str | None = None
    branch: str | None = None


class StagingRecord(StoredRecord):
    kind: Literal["staging"] = "staging"
    status: Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"] = "queued"
    # Deploy Preview Factory's saved steps (ADR 0212); the job's own model types it as PreviewState.
    preview: dict[str, Any] | None = None


MODELS = {"dashboard": DashboardRecord, "resources": ResourcesRecord, "docs": DocsRecord, "staging": StagingRecord}
