"""Factory Dashboard deployment records, persistence operations, and SSH configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sandbox._deploy_state import utc_now_iso
from sandbox.deployments._progress import (
    ProviderWaitFailed,
    WaitingCheckpoint,
    WaitingForProvider,
)

DashboardDeployTargetKind = Literal["apex"]
DashboardDeployStatus = Literal[
    "queued", "cloning", "building", "waiting", "draining", "backend", "restoring", "deploying", "ready", "failed", "partial"
]


class PhaseTiming(BaseModel):
    """One measured deployment phase, kept on the durable job record."""

    phase: str
    status: Literal["passed", "failed", "skipped"] = "passed"
    started_at: str
    finished_at: str
    duration_ms: int
    detail: str | None = None


class ComponentOutcome(BaseModel):
    """What a deployment job did to one artifact or deployed component."""

    component: str
    action: Literal["built", "reused", "updated", "unchanged", "skipped", "verified", "failed"]
    status: Literal["passed", "failed", "skipped"] = "passed"
    fingerprint: str | None = None
    digest: str | None = None
    source_commit: str | None = None
    duration_ms: int | None = None
    detail: str | None = None


class ArtifactProvenance(BaseModel):
    """The actual source commit and immutable digest of an artifact used by a release."""

    component: str
    fingerprint: str
    digest: str | None = None
    source_commit: str | None = None
    reference: str | None = None
    package: str | None = None
    kind: str | None = None


class DashboardDeployPayload(BaseModel):
    """HTTP payload submitted from Deployment Dashboard to deploy main to App Base Domain."""

    target: DashboardDeployTargetKind = "apex"
    supersede: bool = False


class DashboardDeployRecord(BaseModel):
    """Durable state record for a Deployment-Backend-triggered dashboard deployment."""

    deploy_id: str
    target: DashboardDeployTargetKind = "apex"
    status: DashboardDeployStatus = "queued"
    current_label: str = "Queued dashboard deployment"
    target_url: str | None = None
    commit_short: str | None = None
    commit: str | None = None
    previous_commit: str | None = None
    previous_config_secret: str | None = None
    config_secret: str | None = None
    backend_verified: bool = False
    dashboard_only: bool = False
    retry_of: str | None = None
    control_plane_url: str | None = None
    logs: list[str] = Field(default_factory=list)
    phase_timings: list[PhaseTiming] = Field(default_factory=list)
    component_outcomes: list[ComponentOutcome] = Field(default_factory=list)
    artifacts: list[ArtifactProvenance] = Field(default_factory=list)
    waiting_checkpoint: WaitingCheckpoint | None = None
    error: str | None = None
    recovery_required: bool = False
    recovery_command: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class DashboardDeployStatusResponse(BaseModel):
    """Response returned by GET /api/dashboard/deploy."""

    deploy: DashboardDeployRecord | None = None


def ensure_headless_ssh_config(ssh_dir: Path | None = None) -> None:
    """Configures non-interactive SSH without choosing a host-key policy."""
    target_dir = ssh_dir or (Path.home() / ".ssh")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_dir.chmod(0o700)
    cfg_path = target_dir / "config"
    existing = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    if "BatchMode yes" not in existing:
        block = "Host *\n  BatchMode yes\n"
        content = (existing.rstrip() + "\n\n" + block) if existing.strip() else block
        cfg_path.write_text(content, encoding="utf-8")
    cfg_path.chmod(0o600)
