import { z } from "zod";

export const DashboardDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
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
  "deploying",
  "ready",
  "failed",
]);
export type DocsDeployStatus = z.infer<typeof DocsDeployStatusSchema>;

export const ResourcesDeployStatusSchema = z.enum([
  "queued",
  "cloning",
  "building",
  "deploying",
  "ready",
  "failed",
]);
export type ResourcesDeployStatus = z.infer<typeof ResourcesDeployStatusSchema>;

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
  error: z.string().nullable().optional().default(null),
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
  created_at: z.string(),
  updated_at: z.string(),
});
export type ResourcesDeployRecord = z.infer<typeof ResourcesDeployRecordSchema>;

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
  latest_deploy: DashboardDeployRecord | null;
  latest_resources_deploy: ResourcesDeployRecord | null;
  latest_docs_deploy: DocsDeployRecord | null;
}

export type AnyDeployStatus = DashboardDeployStatus | ResourcesDeployStatus | DocsDeployStatus;
export type AnyDeployRecord = DashboardDeployRecord | ResourcesDeployRecord | DocsDeployRecord;

export function isActiveDeployStatus(status: AnyDeployStatus | null | undefined): boolean {
  return Boolean(status && !["ready", "failed", "partial"].includes(status));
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
