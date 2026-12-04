"""Factory Dashboard deployment records, persistence operations, and SSH configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sandbox._deploy_state import utc_now_iso

DashboardDeployTargetKind = Literal["apex"]
DashboardDeployStatus = Literal[
    "queued", "cloning", "building", "draining", "backend", "restoring", "deploying", "ready", "failed", "partial"
]

class DashboardDeployConflictError(RuntimeError):
    """Raised when a dashboard deployment is already queued or running."""


class DashboardDeployPayload(BaseModel):
    """HTTP payload submitted from Deployment Dashboard to deploy main to App Base Domain."""

    target: DashboardDeployTargetKind = "apex"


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
