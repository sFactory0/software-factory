"""Local Pydantic contracts matching the deployment records without Modal imports."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sandbox.dashboard_self_deploy import ArtifactProvenance, ComponentOutcome, PhaseTiming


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


class DashboardRecord(StoredRecord):
    kind: Literal["dashboard"] = "dashboard"
    status: Literal["queued", "cloning", "building", "draining", "backend", "restoring", "deploying", "ready", "failed", "partial"] = "queued"
    target: Literal["apex"] = "apex"
    previous_commit: str | None = None
    previous_config_secret: str | None = None
    backend_verified: bool = False
    dashboard_only: bool = False
    retry_of: str | None = None
    control_plane_url: str | None = None


class ResourcesRecord(StoredRecord):
    kind: Literal["resources"] = "resources"
    status: Literal["queued", "cloning", "building", "deploying", "ready", "failed"] = "queued"


class DocsRecord(StoredRecord):
    kind: Literal["docs"] = "docs"
    status: Literal["queued", "cloning", "building", "deploying", "ready", "failed"] = "queued"
    project_name: str | None = None
    branch: str | None = None


class StagingRecord(StoredRecord):
    kind: Literal["staging"] = "staging"
    status: Literal["queued", "cloning", "building", "deploying", "ready", "failed"] = "queued"
    with_testing_worker: bool = False


MODELS = {"dashboard": DashboardRecord, "resources": ResourcesRecord, "docs": DocsRecord, "staging": StagingRecord}
