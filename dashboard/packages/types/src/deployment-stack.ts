import { z } from "zod";

export const DeploymentStackRunSchema = z.object({
  run_id: z.string(),
  status: z.enum(["running", "ready", "failed", "partial"]),
  commit: z.string(),
  commit_short: z.string(),
  current_label: z.string(),
  error: z.string().nullable(),
  logs: z.array(z.string()),
  started_at: z.string(),
  updated_at: z.string(),
  host_verified: z.boolean(),
  vercel_verified: z.boolean(),
  release_version: z.string().nullable().optional(),
});

export const DeploymentStackStatusSchema = z.object({
  available: z.boolean(),
  configured: z.boolean(),
  running_backend_commit: z.string().nullable(),
  running_backend_fingerprint: z.string().nullable(),
  running_dashboard_commit: z.string().nullable(),
  running_dashboard_fingerprint: z.string().nullable(),
  target_commit: z.string().nullable(),
  deployment_channel: z.string().optional(),
  target_release_version: z.string().nullable().optional(),
  active_run: DeploymentStackRunSchema.nullable(),
  latest_run: DeploymentStackRunSchema.nullable(),
  blocked_reasons: z.array(z.string()),
});

export type DeploymentStackRun = z.infer<typeof DeploymentStackRunSchema>;
export type DeploymentStackStatus = z.infer<typeof DeploymentStackStatusSchema>;
