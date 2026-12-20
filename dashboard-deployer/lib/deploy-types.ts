import { z } from "zod";

export const DashboardDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
  "waiting",
  "draining",
  "backend",
  "restoring",
  "partial",
  "deploying",
  "ready",
  "failed",
]);
export type DashboardDeployStatus = z.infer<typeof DashboardDeployStatusSchema>;

export const DocsDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
  "waiting",
  "deploying",
  "ready",
  "failed",
]);
export type DocsDeployStatus = z.infer<typeof DocsDeployStatusSchema>;

export const ResourcesDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
  "waiting",
  "deploying",
  "ready",
  "failed",
]);
export type ResourcesDeployStatus = z.infer<typeof ResourcesDeployStatusSchema>;

export const StagingDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
  "waiting",
  "deploying",
  "ready",
  "failed",
]);
export type StagingDeployStatus = z.infer<typeof StagingDeployStatusSchema>;

/** Shared durable provider-wait checkpoint across Deployment Backend jobs and Deployment Stack runs. */
export const WaitingCheckpointSchema = z.object({
  wait_kind: z.enum(["build", "deployment"]),
  kind: z.string(),
  commit: z.string(),
  stack: z.string().nullable().optional().default(null),
  plan: z.record(z.string(), z.unknown()).optional().default({}),
  workflow_file: z.string().nullable().optional().default(null),
  workflow_run_id: z.number().int().nullable().optional().default(null),
  workflow_run_url: z.string().nullable().optional().default(null),
  workflow_dispatched_at: z.string().nullable().optional().default(null),
  workflow_ref: z.string().nullable().optional().default(null),
  artifact_components: z.array(z.string()).optional().default([]),
  artifact_references: z.array(z.string()).optional().default([]),
  deployment_ids: z.record(z.string(), z.string()).optional().default({}),
  deployment_commits: z.record(z.string(), z.string()).optional().default({}),
  deployment_states: z.record(z.string(), z.string()).optional().default({}),
  backend_verified: z.boolean().optional().default(false),
  host_verified: z.boolean().optional().default(false),
  compatibility_verified: z.boolean().optional().default(false),
  provider_state: z.string().nullable().optional().default(null),
  started_at: z.string(),
  updated_at: z.string(),
  last_refresh_at: z.string().nullable().optional().default(null),
  refresh_requested_at: z.string().nullable().optional().default(null),
  error: z.string().nullable().optional().default(null),
});
export type WaitingCheckpoint = z.infer<typeof WaitingCheckpointSchema>;

export const PhaseTimingSchema = z.object({
  phase: z.string(),
  status: z.enum(["passed", "failed", "skipped"]).optional().default("passed"),
  started_at: z.string(),
  finished_at: z.string(),
  duration_ms: z.number(),
  detail: z.string().nullable().optional().default(null),
});
export const ComponentOutcomeSchema = z.object({
  component: z.string(),
  action: z.enum(["built", "reused", "updated", "unchanged", "skipped", "verified", "failed"]),
  status: z.enum(["passed", "failed", "skipped"]).optional().default("passed"),
  fingerprint: z.string().nullable().optional().default(null),
  digest: z.string().nullable().optional().default(null),
  source_commit: z.string().nullable().optional().default(null),
  duration_ms: z.number().nullable().optional().default(null),
  detail: z.string().nullable().optional().default(null),
});
export const ArtifactProvenanceSchema = z.object({
  component: z.string(),
  fingerprint: z.string(),
  digest: z.string().nullable().optional().default(null),
  source_commit: z.string().nullable().optional().default(null),
  reference: z.string().nullable().optional().default(null),
  package: z.string().nullable().optional().default(null),
  kind: z.string().nullable().optional().default(null),
});
export const DashboardDeployRecordSchema = z.object({
  deploy_id: z.string(),
  target: z.literal("apex").default("apex"),
  status: DashboardDeployStatusSchema,
  current_label: z.string(),
  target_url: z.string().nullable().optional().default(null),
  commit_short: z.string().nullable().optional().default(null),
  control_plane_url: z.string().nullable().optional().default(null),
  commit: z.string().nullable().optional().default(null),
  backend_verified: z.boolean().optional().default(false),
  dashboard_only: z.boolean().optional().default(false),
  logs: z.array(z.string()).optional().default([]),
  phase_timings: z.array(PhaseTimingSchema).optional().default([]),
  component_outcomes: z.array(ComponentOutcomeSchema).optional().default([]),
  artifacts: z.array(ArtifactProvenanceSchema).optional().default([]),
  error: z.string().nullable().optional().default(null),
  recovery_required: z.boolean().optional().default(false),
  recovery_command: z.string().nullable().optional().default(null),
  waiting_checkpoint: WaitingCheckpointSchema.nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});
export type DashboardDeployRecord = z.infer<typeof DashboardDeployRecordSchema>;

export const DocsDeployRecordSchema = z.object({
  deploy_id: z.string(),
  status: DocsDeployStatusSchema,
  current_label: z.string(),
  target_url: z.string().nullable().optional().default(null),
  project_name: z.string().nullable().optional().default(null),
  branch: z.string().nullable().optional().default(null),
  commit: z.string().nullable().optional().default(null),
  commit_short: z.string().nullable().optional().default(null),
  logs: z.array(z.string()).optional().default([]),
  error: z.string().nullable().optional().default(null),
  recovery_required: z.boolean().optional().default(false),
  recovery_command: z.string().nullable().optional().default(null),
  waiting_checkpoint: WaitingCheckpointSchema.nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});
export type DocsDeployRecord = z.infer<typeof DocsDeployRecordSchema>;

export const ResourcesDeployRecordSchema = z.object({
  deploy_id: z.string(),
  status: ResourcesDeployStatusSchema,
  current_label: z.string(),
  target_url: z.string().nullable().optional().default(null),
  commit: z.string().nullable().optional().default(null),
  commit_short: z.string().nullable().optional().default(null),
  logs: z.array(z.string()).optional().default([]),
  error: z.string().nullable().optional().default(null),
  recovery_required: z.boolean().optional().default(false),
  recovery_command: z.string().nullable().optional().default(null),
  waiting_checkpoint: WaitingCheckpointSchema.nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});
export type ResourcesDeployRecord = z.infer<typeof ResourcesDeployRecordSchema>;

export const StagingDeployRecordSchema = z.object({
  deploy_id: z.string(),
  status: StagingDeployStatusSchema,
  current_label: z.string(),
  target_url: z.string().nullable().optional().default(null),
  commit: z.string().nullable().optional().default(null),
  commit_short: z.string().nullable().optional().default(null),
  with_testing_worker: z.boolean().optional().default(false),
  logs: z.array(z.string()).optional().default([]),
  error: z.string().nullable().optional().default(null),
  recovery_required: z.boolean().optional().default(false),
  recovery_command: z.string().nullable().optional().default(null),
  waiting_checkpoint: WaitingCheckpointSchema.nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});
export type StagingDeployRecord = z.infer<typeof StagingDeployRecordSchema>;

export const StagingDeployStatusResponseSchema = z.object({
  deploy: StagingDeployRecordSchema.nullable().optional().default(null),
});
export type StagingDeployStatusResponse = z.infer<
  typeof StagingDeployStatusResponseSchema
>;

export const DashboardDeployStatusResponseSchema = z.object({
  deploy: DashboardDeployRecordSchema.nullable().optional().default(null),
});
export type DashboardDeployStatusResponse = z.infer<
  typeof DashboardDeployStatusResponseSchema
>;

export const DocsDeployStatusResponseSchema = z.object({
  deploy: DocsDeployRecordSchema.nullable().optional().default(null),
});
export type DocsDeployStatusResponse = z.infer<
  typeof DocsDeployStatusResponseSchema
>;

export const ResourcesDeployStatusResponseSchema = z.object({
  deploy: ResourcesDeployRecordSchema.nullable().optional().default(null),
});
export type ResourcesDeployStatusResponse = z.infer<
  typeof ResourcesDeployStatusResponseSchema
>;

export const VersionInfoSchema = z.object({
  commit: z.string(),
  commit_short: z.string(),
  ref: z.string(),
  dirty: z.boolean(),
});
export type VersionInfo = z.infer<typeof VersionInfoSchema>;

export const WorkerStatusSchema = z.object({
  alive: z.boolean(),
  pid: z.string().nullable().optional().default(null),
  last_seen: z.string().nullable().optional().default(null),
  free_bytes: z.number().nullable().optional().default(null),
});
export type WorkerStatus = z.infer<typeof WorkerStatusSchema>;

export const DeploymentBackendStatusSchema = z.object({
  enabled: z.boolean().optional().default(false),
  submissions: z.boolean().optional().default(false),
  maintenance_owner: z.string().nullable().optional().default(null),
  workers: z.record(z.string(), WorkerStatusSchema).optional().default({}),
  disk_free_bytes: z.number().nullable().optional().default(null),
  min_free_bytes: z.number().optional().default(8 * 1024 ** 3),
  artifact_fingerprint: z.string().nullable().optional().default(null),
});
export type DeploymentBackendStatus = z.infer<typeof DeploymentBackendStatusSchema>;

export const CommitDetailsSchema = z.object({
  sha: z.string(),
  short: z.string(),
  message: z.string(),
  committed_at: z.string(),
  url: z.string(),
});
export type CommitDetails = z.infer<typeof CommitDetailsSchema>;

export const LookupFailureSchema = z.object({
  reason: z.string(),
  message: z.string(),
  at: z.string(),
  reset_at: z.string().nullable().optional().default(null),
});
export type LookupFailure = z.infer<typeof LookupFailureSchema>;

export const DeployedSideSchema = z.object({
  requested: z.string().nullable().optional().default(null),
  dirty: z.boolean().optional().default(false),
  commit: CommitDetailsSchema.nullable().optional().default(null),
  failure: LookupFailureSchema.nullable().optional().default(null),
});
export type DeployedSide = z.infer<typeof DeployedSideSchema>;

export const CommitStateSchema = z.enum(["up_to_date", "behind", "diverged", "ahead"]);
export type CommitState = z.infer<typeof CommitStateSchema>;

export const ComparisonSchema = z.object({
  state: CommitStateSchema,
  deployed_sha: z.string(),
  main_sha: z.string(),
  behind_main: z.number().int().nonnegative(),
  ahead_of_main: z.number().int().nonnegative(),
});
export type Comparison = z.infer<typeof ComparisonSchema>;

/** One Deploy Kind's side of the saved Commit Comparison. */
export const CommitTargetSchema = z.object({
  deployed: DeployedSideSchema.nullable().optional().default(null),
  comparison: ComparisonSchema.nullable().optional().default(null),
});
export type CommitTarget = z.infer<typeof CommitTargetSchema>;

/** The saved Commit Comparison served by Deployment Backend. Reading it never calls GitHub. */
export const CommitComparisonSchema = z.object({
  repository: z.string().nullable().optional().default(null),
  configured: z.boolean().optional().default(true),
  last_success_at: z.string().nullable().optional().default(null),
  last_attempt_at: z.string().nullable().optional().default(null),
  last_failure: LookupFailureSchema.nullable().optional().default(null),
  main: CommitDetailsSchema.nullable().optional().default(null),
  targets: z.record(z.string(), CommitTargetSchema).optional().default({}),
  /** Legacy dashboard-only mirror; older backends return it, and older dashboards still read it. */
  deployed: DeployedSideSchema.nullable().optional().default(null),
  comparison: ComparisonSchema.nullable().optional().default(null),
});
export type CommitComparison = z.infer<typeof CommitComparisonSchema>;

export interface DeployerStatusPayload {
  apps_base_domain: string | null;
  target_url: string | null;
  resources_target_url: string | null;
  docs_target_url: string | null;
  deployer_commit: string | null;
  deployment_backend_configured: boolean;
  deployment_backend_error: string | null;
  control_plane_configured: boolean;
  control_plane_error: string | null;
  control_plane_version: VersionInfo | null;
  live_dashboard_commit: string | null;
  live_dashboard_reachable: boolean;
  live_resources_commit: string | null;
  live_resources_reachable: boolean;
  live_docs_commit: string | null;
  live_docs_reachable: boolean;
  /** Staging Factory (ADR 0212); null when the Deployment Backend predates the kind. */
  staging_target_url: string | null;
  live_staging_commit: string | null;
  live_staging_reachable: boolean;
  latest_deploy: DashboardDeployRecord | null;
  latest_resources_deploy: ResourcesDeployRecord | null;
  latest_docs_deploy: DocsDeployRecord | null;
  latest_staging_deploy: StagingDeployRecord | null;
  /** Per-kind worker liveness. Null means the Deployment Backend predates `/api/status`. */
  workers: Record<string, WorkerStatus> | null;
  disk_free_bytes: number | null;
  min_free_bytes: number;
}

export type AnyDeployStatus =
  | DashboardDeployStatus
  | ResourcesDeployStatus
  | DocsDeployStatus
  | StagingDeployStatus;
export type AnyDeployRecord =
  | DashboardDeployRecord
  | ResourcesDeployRecord
  | DocsDeployRecord
  | StagingDeployRecord;

export function isActiveDeployStatus(status: AnyDeployStatus | null | undefined): boolean {
  return Boolean(status && !["ready", "failed", "partial", "waiting"].includes(status));
}

export function isWaitingDeployStatus(status: AnyDeployStatus | null | undefined): boolean {
  return status === "waiting";
}

/** The one explicit Refresh action a waiting record accepts, or null when not waiting. */
export function waitingRefreshAction(record: {
  status: AnyDeployStatus;
  waiting_checkpoint?: WaitingCheckpoint | null;
} | null | undefined): "build" | "deployment" | null {
  if (!record || record.status !== "waiting" || !record.waiting_checkpoint) return null;
  return record.waiting_checkpoint.wait_kind;
}

export function waitingRefreshLabel(action: "build" | "deployment" | null): string {
  if (action === "build") return "Refresh build status";
  if (action === "deployment") return "Refresh deployment status";
  return "Refresh";
}

export function isActiveDashboardDeploy(
  deploy: DashboardDeployRecord | null | undefined,
): boolean {
  return Boolean(deploy && isActiveDeployStatus(deploy.status));
}

export function isActiveResourcesDeploy(
  deploy: ResourcesDeployRecord | null | undefined,
): boolean {
  return Boolean(deploy && isActiveDeployStatus(deploy.status));
}

export function isActiveDocsDeploy(
  deploy: DocsDeployRecord | null | undefined,
): boolean {
  return Boolean(deploy && isActiveDeployStatus(deploy.status));
}

export function isActiveStagingDeploy(
  deploy: StagingDeployRecord | null | undefined,
): boolean {
  return Boolean(deploy && isActiveDeployStatus(deploy.status));
}

export async function extractApiError(res: Response): Promise<string> {
  try {
    const data = (await res.json()) as { detail?: unknown; message?: string };
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail;
    if (
      data.detail &&
      typeof data.detail === "object" &&
      "message" in data.detail &&
      typeof (data.detail as { message?: unknown }).message === "string"
    ) {
      return (data.detail as { message: string }).message;
    }
    if (typeof data.message === "string" && data.message.trim()) return data.message;
  } catch {
    // Ignore non-JSON error bodies and fall back to status text.
  }
  return `Request failed (${res.status} ${res.statusText})`;
}
