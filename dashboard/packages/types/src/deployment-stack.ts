import { z } from "zod";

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

export const DeploymentStackRunSchema = z
  .object({
    run_id: z.string(),
    status: z.enum(["running", "waiting", "ready", "failed", "partial"]),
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
    deployer_input_fingerprint: z.string().nullable().optional(),
    waiting_checkpoint: WaitingCheckpointSchema.nullable().optional().default(null),
  })
  .superRefine((run, context) => {
    if (run.status === "waiting" && !run.waiting_checkpoint) {
      context.addIssue({
        code: "custom",
        message: "A waiting Core Deployment Stack run requires a waiting_checkpoint.",
        path: ["waiting_checkpoint"],
      });
    }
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
