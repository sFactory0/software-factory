"""Factory Dashboard deployment records, persistence operations, and SSH configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from sandbox._deploy_state import (
    create_deploy_job,
    get_deploy_job,
    get_latest_deploy_job,
    update_deploy_job,
)
from sandbox._deploy_state import utc_now_iso

DashboardDeployTargetKind = Literal["apex"]
DashboardDeployStatus = Literal[
    "queued", "cloning", "building", "draining", "backend", "restoring", "deploying", "ready", "failed", "partial"
]

_DASHBOARD_DEPLOYS_SUBDIR = "dashboard-deploys"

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
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class DashboardDeployStatusResponse(BaseModel):
    """Response returned by GET /api/dashboard/deploy."""

    deploy: DashboardDeployRecord | None = None


class DashboardDeployStateMixin:
    """FactoryStateStore mixin persisting DashboardDeployRecord JSON files."""

    def create_dashboard_deploy(
        self,
        target: DashboardDeployTargetKind = "apex",
        *,
        control_plane_url: str | None = None,
    ) -> DashboardDeployRecord:
        """Persists a new queued DashboardDeployRecord if no active deployment is running."""
        return create_deploy_job(
            self,
            subdir=_DASHBOARD_DEPLOYS_SUBDIR,
            model_cls=DashboardDeployRecord,
            conflict_exc_cls=DashboardDeployConflictError,
            conflict_noun="Dashboard deployment",
            build_record=lambda: DashboardDeployRecord(
                deploy_id=f"dash-{uuid.uuid4().hex[:12]}",
                target=target,
                current_label="Queued production deploy (App Base Domain)",
                control_plane_url=control_plane_url,
            ),
        )

    def get_dashboard_deploy(self, deploy_id: str, *, reload: bool = True) -> DashboardDeployRecord | None:
        """Loads one DashboardDeployRecord by ID."""
        return get_deploy_job(
            self,
            subdir=_DASHBOARD_DEPLOYS_SUBDIR,
            model_cls=DashboardDeployRecord,
            deploy_id=deploy_id,
            reload=reload,
        )

    def get_latest_dashboard_deploy(self, *, reload: bool = True) -> DashboardDeployRecord | None:
        """Returns the most recent DashboardDeployRecord, if any."""
        return get_latest_deploy_job(
            self,
            subdir=_DASHBOARD_DEPLOYS_SUBDIR,
            model_cls=DashboardDeployRecord,
            reload=reload,
        )

    def update_dashboard_deploy(
        self,
        deploy_id: str,
        *,
        append_logs: list[str] | None = None,
        **updates: Any,
    ) -> DashboardDeployRecord:
        """Reloads, updates fields/logs on a DashboardDeployRecord, and commits."""
        return update_deploy_job(
            self,
            subdir=_DASHBOARD_DEPLOYS_SUBDIR,
            model_cls=DashboardDeployRecord,
            deploy_id=deploy_id,
            missing_label="Dashboard deploy",
            append_logs=append_logs,
            **updates,
        )


def ensure_headless_ssh_config(ssh_dir: Path | None = None) -> None:
    """Configures non-interactive SSH host key acceptance for headless Modal deploy workers."""
    target_dir = ssh_dir or (Path.home() / ".ssh")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_dir.chmod(0o700)
    cfg_path = target_dir / "config"
    existing = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    if "StrictHostKeyChecking accept-new" not in existing:
        block = "Host *\n  BatchMode yes\n  StrictHostKeyChecking accept-new\n"
        content = (existing.rstrip() + "\n\n" + block) if existing.strip() else block
        cfg_path.write_text(content, encoding="utf-8")
    cfg_path.chmod(0o600)
