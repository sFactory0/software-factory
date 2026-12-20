import {
  getDeploymentBlockers,
  type DeploymentTarget,
  type LatestDeployments,
} from "../deployment-controls";
import {
  isActiveDeployStatus,
  type AnyDeployRecord,
  type AnyDeployStatus,
  type DashboardDeployRecord,
  type DeployerStatusPayload,
  type DocsDeployRecord,
  type VersionInfo,
  type WaitingCheckpoint,
} from "../deploy-types";

export const DEFAULT_LOG_TAIL = 40;
export const MAX_LOG_TAIL = 200;
export const POLL_AFTER_MS = 2500;

export interface LogTail {
  lines: string[];
  total_lines: number;
  truncated: boolean;
}

export interface DeploySummary {
  deploy_id: string;
  status: AnyDeployStatus;
  current_label: string;
  commit_short: string | null;
  error: string | null;
  recovery_required: boolean;
  waiting_checkpoint: WaitingCheckpoint | null;
  updated_at: string;
}

export interface TargetStatusView {
  target: DeploymentTarget;
  target_url: string | null;
  live_commit: string | null;
  reachable: boolean;
  latest: DeploySummary | null;
  deployable: boolean;
  blocked_reasons: string[];
}

export interface DeploymentStatusView {
  generated_at: string;
  apps_base_domain: string | null;
  deployer_commit: string | null;
  configured: {
    control_plane: boolean;
    deployment_backend: boolean;
  };
  backend: VersionInfo | null;
  targets: Record<DeploymentTarget, TargetStatusView>;
  errors: {
    control_plane: string | null;
    deployment_backend: string | null;
  };
  poll_after_ms: number | null;
}

export interface DeploymentDetailView {
  deploy_id: string;
  target: DeploymentTarget;
  status: AnyDeployStatus;
  current_label: string;
  commit: string | null;
  commit_short: string | null;
  target_url: string | null;
  error: string | null;
  recovery_required: boolean;
  recovery_command: string | null;
  waiting_checkpoint: WaitingCheckpoint | null;
  created_at: string;
  updated_at: string;
  backend_verified?: boolean;
  dashboard_only?: boolean;
  project_name?: string | null;
  branch?: string | null;
  logs?: LogTail;
}

export interface BuildDeployViewOptions {
  include_logs?: boolean;
  log_tail?: number;
}

export function tailLogs(
  logs: string[] | undefined,
  tail: number = DEFAULT_LOG_TAIL,
): LogTail {
  const all = logs ?? [];
  const requested =
    typeof tail === "number" && Number.isFinite(tail)
      ? Math.trunc(tail)
      : DEFAULT_LOG_TAIL;
  const limit = Math.min(Math.max(requested, 1), MAX_LOG_TAIL);
  const start = Math.max(0, all.length - limit);
  return {
    lines: all.slice(start),
    total_lines: all.length,
    truncated: start > 0,
  };
}

function summarize(record: AnyDeployRecord | null | undefined): DeploySummary | null {
  if (!record) return null;
  return {
    deploy_id: record.deploy_id,
    status: record.status,
    current_label: record.current_label,
    commit_short: record.commit_short ?? null,
    error: record.error ?? null,
    recovery_required: record.recovery_required ?? false,
    waiting_checkpoint: record.waiting_checkpoint ?? null,
    updated_at: record.updated_at,
  };
}

export function buildStatusView(
  status: DeployerStatusPayload,
  now: Date = new Date(),
): DeploymentStatusView {
  const latest: LatestDeployments = {
    dashboard: status.latest_deploy,
    resources: status.latest_resources_deploy,
    docs: status.latest_docs_deploy,
    staging: status.latest_staging_deploy,
  };

  const target = (
    name: DeploymentTarget,
    record: AnyDeployRecord | null,
    targetUrl: string | null,
    liveCommit: string | null,
    reachable: boolean,
  ): TargetStatusView => {
    const blockers = getDeploymentBlockers(name, status, latest);
    return {
      target: name,
      target_url: targetUrl,
      live_commit: liveCommit,
      reachable,
      latest: summarize(record),
      deployable: blockers.length === 0,
      blocked_reasons: blockers,
    };
  };

  const anyActive = [latest.dashboard, latest.resources, latest.docs, latest.staging].some(
    (record) => (record ? isActiveDeployStatus(record.status) : false),
  );

  return {
    generated_at: now.toISOString(),
    apps_base_domain: status.apps_base_domain,
    deployer_commit: status.deployer_commit,
    configured: {
      control_plane: status.control_plane_configured,
      deployment_backend: status.deployment_backend_configured,
    },
    backend: status.control_plane_version,
    targets: {
      dashboard: target(
        "dashboard",
        status.latest_deploy,
        status.target_url ?? status.latest_deploy?.target_url ?? null,
        status.live_dashboard_commit,
        status.live_dashboard_reachable,
      ),
      resources: target(
        "resources",
        status.latest_resources_deploy,
        status.resources_target_url ??
          status.latest_resources_deploy?.target_url ??
          null,
        status.live_resources_commit,
        status.live_resources_reachable,
      ),
      docs: target(
        "docs",
        status.latest_docs_deploy,
        status.docs_target_url ?? status.latest_docs_deploy?.target_url ?? null,
        status.live_docs_commit,
        status.live_docs_reachable,
      ),
      staging: target(
        "staging",
        status.latest_staging_deploy,
        status.staging_target_url ?? status.latest_staging_deploy?.target_url ?? null,
        status.live_staging_commit,
        status.live_staging_reachable,
      ),
    },
    errors: {
      control_plane: status.control_plane_error,
      deployment_backend: status.deployment_backend_error,
    },
    poll_after_ms: anyActive ? POLL_AFTER_MS : null,
  };
}

export function buildDeployView(
  target: DeploymentTarget,
  record: AnyDeployRecord,
  options: BuildDeployViewOptions = {},
): DeploymentDetailView {
  const detail: DeploymentDetailView = {
    deploy_id: record.deploy_id,
    target,
    status: record.status,
    current_label: record.current_label,
    commit: record.commit ?? null,
    commit_short: record.commit_short ?? null,
    target_url: record.target_url ?? null,
    error: record.error ?? null,
    recovery_required: record.recovery_required ?? false,
    recovery_command: record.recovery_command ?? null,
    waiting_checkpoint: record.waiting_checkpoint ?? null,
    created_at: record.created_at,
    updated_at: record.updated_at,
  };

  if (target === "dashboard") {
    const dashboard = record as DashboardDeployRecord;
    detail.backend_verified = dashboard.backend_verified ?? false;
    detail.dashboard_only = dashboard.dashboard_only ?? false;
  } else if (target === "docs") {
    const docs = record as DocsDeployRecord;
    detail.project_name = docs.project_name ?? null;
    detail.branch = docs.branch ?? null;
  }

  if (options.include_logs) {
    detail.logs = tailLogs(record.logs, options.log_tail);
  }

  return detail;
}
