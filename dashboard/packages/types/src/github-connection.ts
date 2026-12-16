import { z } from "zod";
import { HostConfigItemSchema } from "./host-config";

export const GitHubConnectionStateSchema = z.enum([
  "not_connected",
  "pending_manifest",
  "pending_install",
  "connected",
  "error",
]);

export const GitHubConnectionSchema = z.object({
  state: GitHubConnectionStateSchema,
  organization: z.string().nullable(),
  app_id: z.string().nullable(),
  app_slug: z.string().nullable(),
  installation_id: z.string().nullable(),
  repository_selection: z.enum(["all", "selected"]).nullable(),
  permissions: z.record(z.string(), z.string()),
  repositories_count: z.number().int().nullable(),
  verified_at: z.string().nullable(),
  error: z.string().nullable(),
  updated_at: z.string().nullable(),
});

export const GitHubPendingFlowSchema = z.object({
  phase: z.enum(["manifest", "install"]),
  account_type: z.enum(["organization", "user"]),
  organization: z.string().nullable(),
  expires_at: z.string(),
  app_slug: z.string().optional(),
  install_url: z.string().optional(),
});

export const GitHubCleanupSchema = z.object({
  id: z.string(),
  repository: z.string(),
  sandbox_id: z.string(),
  backend: z.string(),
  expires_at: z.string(),
  revoked: z.boolean(),
  cleanup_pending: z.boolean(),
  created_at: z.string(),
});

export const GitHubConnectionViewSchema = z.object({
  configured: z.boolean(),
  state: GitHubConnectionStateSchema,
  connection: GitHubConnectionSchema,
  pending_flow: GitHubPendingFlowSchema.nullable(),
  pending_cleanup: z.array(GitHubCleanupSchema),
  error: z.string().nullable(),
  settings: z.array(HostConfigItemSchema),
  private_key: HostConfigItemSchema,
});

export const GitHubManifestStartSchema = z.object({
  flow_state: z.string(),
  manifest: z.record(z.string(), z.unknown()),
  manifest_url: z.string(),
  expires_at: z.string(),
  callback_url: z.string(),
});

export const GitHubRemoveConnectionSchema = z.object({
  removed: z.boolean(),
});

export type GitHubConnectionState = z.infer<typeof GitHubConnectionStateSchema>;
export type GitHubConnection = z.infer<typeof GitHubConnectionSchema>;
export type GitHubPendingFlow = z.infer<typeof GitHubPendingFlowSchema>;
export type GitHubCleanup = z.infer<typeof GitHubCleanupSchema>;
export type GitHubConnectionView = z.infer<typeof GitHubConnectionViewSchema>;
export type GitHubManifestStart = z.infer<typeof GitHubManifestStartSchema>;
