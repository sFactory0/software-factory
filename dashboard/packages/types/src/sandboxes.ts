import { z } from "zod";
import { T3ConnectLinkSchema } from "./t3-connect";
import { LaunchOptionValuesSchema } from "./launch-options";

/** Complete resolved runtime, tooling, and source context choices for a Development Sandbox (ADR 0166). */
export const SandboxLaunchConfigSchema = z.object({
  vm: z.boolean(),
  memory: z.number().int().nullable(),
  admin: z.boolean().optional().default(false),
  modal: z.boolean(),
  sops: z.boolean(),
  react_native: z.boolean(),
  metro_port: z.number().int(),
  no_cloudflare: z.boolean(),
  xfce: z.boolean(),
  xfce_port: z.number().int(),
  xfce_password: z.string().nullable().optional(),
  xfce_password_configured: z.boolean().optional(),
  testing: z.boolean(),
  repo: z.string().nullable(),
  github_branch: z.string().nullable(),
});
export type SandboxLaunchConfig = z.infer<typeof SandboxLaunchConfigSchema>;

/** What a Development Sandbox was launched with, recorded by the Factory Backend (ADR 0121). */
export const SandboxFeaturesSchema = z.object({
  sandbox_id: z.string(),
  sandbox_name: z.string().nullable().optional(),
  app_name: z.string().nullable().optional(),
  profile: z.string().nullable().optional(),
  backend: z.enum(["modal", "openshell", "docker"]).optional(),
  device_id: z.string().nullable().optional(),
  device_name: z.string().nullable().optional(),
  t3_pair_url: z.string().nullable().optional(),
  device_port: z.number().int().nullable().optional(),
  expires_at: z.string().nullable().optional(),
  testing: z.boolean().optional().default(false),
  origin: z.enum(["builder", "sandboxes", "snapshot", "cli"]).optional().default("sandboxes"),
  status: z.enum(["booting", "ready"]).optional().default("ready"),
  t3: z.boolean().optional().default(false),
  t3_url: z.string().nullable().optional(),
  vm: z.boolean().optional().default(false),
  memory: z.number().int().nullable().optional(),
  react_native: z.boolean().optional().default(false),
  browser: z.boolean().optional().default(false),
  xfce: z.boolean().optional().default(false),
  modal: z.boolean().optional().default(false),
  sops: z.boolean().optional().default(false),
  t3_persist: z.boolean().optional().default(false),
  launch_config: SandboxLaunchConfigSchema.nullable().optional(),
  software_factory_commit: z.string().nullable().optional(),
  created_at: z.string().optional(),
  updated_at: z.string().optional(),
});
export type SandboxFeatures = z.infer<typeof SandboxFeaturesSchema>;

export const SandboxSummarySchema = z.object({
  id: z.string(),
  name: z.string().nullable().optional(),
  running: z.boolean(),
  exit_code: z.number().int().nullable().optional(),
  app_name: z.string().nullable().optional(),
  profile: z.string().nullable().optional(),
  backend: z.enum(["modal", "openshell", "docker"]).optional(),
  device_id: z.string().nullable().optional(),
  device_name: z.string().nullable().optional(),
  t3_url: z.string().nullable().optional(),
  expires_at: z.string().nullable().optional(),
  ssh_command: z.string().nullable().optional(),
  ssh_config: z.string().nullable().optional(),
  t3_pair_url: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  timeout_secs: z.number().nullable().optional(),
  /** True for a sandbox still booting; it has no Modal handle yet. */
  booting: z.boolean().optional(),
  /** Null for sandboxes launched where the Factory Backend did not record them. */
  features: SandboxFeaturesSchema.nullable().optional(),
  /** The original fresh-launch Factory commit, preserved through snapshot capture and restore. */
  software_factory_commit: z.string().nullable().optional(),
  workspace_count: z.number().int().optional(),
});
export type SandboxSummary = z.infer<typeof SandboxSummarySchema>;

export const T3PairingLinkStatusSchema = z.enum(["active", "used", "expired"]);
export type T3PairingLinkStatus = z.infer<typeof T3PairingLinkStatusSchema>;

export const T3PairingLinkEntrySchema = z.object({
  id: z.string().nullable().optional(),
  url: z.string(),
  status: T3PairingLinkStatusSchema,
  label: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  expires_at: z.string().nullable().optional(),
});
export type T3PairingLinkEntry = z.infer<typeof T3PairingLinkEntrySchema>;

export const SandboxT3LinksResponseSchema = z.object({
  sandbox_id: z.string(),
  available: z.boolean(),
  reason: z.string().nullable().optional(),
  t3_url: z.string().nullable().optional(),
  links: z.array(T3PairingLinkEntrySchema).default([]),
});
export type SandboxT3LinksResponse = z.infer<typeof SandboxT3LinksResponseSchema>;

/** One active username/password SSH Connection inside a running Modal Development Sandbox. */
export const SshConnectionEntrySchema = z.object({
  username: z.string(),
  host: z.string(),
  port: z.number().int(),
  password: z.string(),
  created_at: z.string().nullable().optional(),
  command: z.string(),
});
export type SshConnectionEntry = z.infer<typeof SshConnectionEntrySchema>;

/** `GET /api/sandboxes/{id}/ssh-connections`: active connections and availability. */
export const SandboxSshConnectionsResponseSchema = z.object({
  sandbox_id: z.string(),
  available: z.boolean(),
  reason: z.string().nullable().optional(),
  connections: z.array(SshConnectionEntrySchema).default([]),
});
export type SandboxSshConnectionsResponse = z.infer<typeof SandboxSshConnectionsResponseSchema>;

/** `DELETE /api/sandboxes/{id}/ssh-connections?username=...`: removal acknowledgement. */
export const SshConnectionDeleteResponseSchema = z.object({
  deleted: z.literal(true),
  username: z.string(),
});
export type SshConnectionDeleteResponse = z.infer<typeof SshConnectionDeleteResponseSchema>;

/** One T3 Code favorite model entry in the Orchestration Spec and a running sandbox's settings.json. */
export const T3FavoriteSchema = z.object({
  provider: z.string(),
  model: z.string(),
});
export type T3Favorite = z.infer<typeof T3FavoriteSchema>;

/** How a sandbox's favorites differ from the saved Orchestration Spec t3.favorites. */
export const T3FavoritesDiffSchema = z.object({
  removed: z.array(T3FavoriteSchema).default([]),
  added: z.array(T3FavoriteSchema).default([]),
  reordered: z.boolean().default(false),
  identical: z.boolean().default(true),
});
export type T3FavoritesDiff = z.infer<typeof T3FavoritesDiffSchema>;

/**
 * `GET /api/sandboxes/{id}/t3-favorites`: a running Modal or Docker Cloud sandbox's T3 Code favorites
 * compared with the saved Orchestration Spec `t3.favorites` (Sync T3Code favorites).
 */
export const SandboxT3FavoritesResponseSchema = z.object({
  sandbox_id: z.string(),
  available: z.boolean(),
  reason: z.string().nullable().optional(),
  favorites: z.array(T3FavoriteSchema).nullable().optional(),
  saved: z.array(T3FavoriteSchema).default([]),
  diff: T3FavoritesDiffSchema,
  t3_state: z.string().optional(),
});
export type SandboxT3FavoritesResponse = z.infer<typeof SandboxT3FavoritesResponseSchema>;

export const HostT3LinksResponseSchema = z.object({
  available: z.boolean(),
  reason: z.string().nullable().optional(),
  t3_url: z.string().nullable().optional(),
  links: z.array(T3PairingLinkEntrySchema).default([]),
});
export type HostT3LinksResponse = z.infer<typeof HostT3LinksResponseSchema>;

/** How an agent's managed instruction copy of the Workstation Context compares with the stored context (ADR 0189). */
export const InstructionCopyStateSchema = z.enum(["matches", "differs", "no_block", "file_missing", "unknown"]);
export type InstructionCopyState = z.infer<typeof InstructionCopyStateSchema>;

/**
 * `GET /api/sandboxes/{id}/context`: what a running Modal sandbox holds now (View context, ADR 0190).
 * The document and report stay raw so "copy JSON" keeps every field; the viewer narrows the fields it shows.
 */
export const SandboxContextResponseSchema = z.object({
  sandbox_id: z.string(),
  available: z.boolean(),
  reason: z.string().nullable().optional(),
  observed_at: z.string().nullable().optional(),
  inspected_from: z.string().nullable().optional(),
  workstation: z
    .object({
      json_path: z.string().nullable().optional(),
      markdown_path: z.string().nullable().optional(),
      document: z.record(z.string(), z.unknown()).nullable().optional(),
      markdown: z.string().nullable().optional(),
      error: z.string().nullable().optional(),
    })
    .nullable()
    .optional(),
  instructions: z
    .array(
      z.object({
        agent: z.string(),
        path: z.string(),
        state: InstructionCopyStateSchema,
        markdown: z.string().nullable().optional(),
        error: z.string().nullable().optional(),
      }),
    )
    .default([]),
  orientation: z
    .object({
      report: z.record(z.string(), z.unknown()).nullable().optional(),
      error: z.string().nullable().optional(),
    })
    .nullable()
    .optional(),
});
export type SandboxContextResponse = z.infer<typeof SandboxContextResponseSchema>;

export const SandboxCostSchema = z.object({
  sandbox_id: z.string(),
  profile: z.string().nullable().optional(),
  cost_usd: z.number().nullable(),
  cost_by_resource_usd: z.record(z.string(), z.number()).optional().default({}),
  duration_seconds: z.number().nullable().optional(),
  billed_cpu_core_seconds: z.number().nullable().optional(),
  billed_memory_gib_seconds: z.number().nullable().optional(),
  since: z.string().nullable().optional(),
  until: z.string().nullable().optional(),
  source: z.enum(["sandbox_stats", "app_stats", "unavailable"]).optional().default("unavailable"),
  cached: z.boolean().optional().default(false),
  error: z.string().nullable().optional(),
});
export type SandboxCost = z.infer<typeof SandboxCostSchema>;

export const SandboxCostsResponseSchema = z.object({
  fetched_at: z.string(),
  costs: z.record(z.string(), SandboxCostSchema).optional().default({}),
});
export type SandboxCostsResponse = z.infer<typeof SandboxCostsResponseSchema>;

export const SnapshotSummarySchema = z.object({
  image_id: z.string(),
  sandbox_id: z.string().nullable().optional(),
  source_sandbox_name: z.string().nullable().optional(),
  name: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  ttl_days: z.number().int().nullable().optional(),
  ttl_seconds: z.number().int().nullable().optional(),
  is_vm: z.boolean().optional().default(false),
  profile: z.string().nullable().optional(),
  software_factory_commit: z.string().nullable().optional(),
  software_factory_dirty: z.string().nullable().optional(),
  rootfs_bytes: z.number().int().nullable().optional(),
  launch_config: SandboxLaunchConfigSchema.nullable().optional(),
  restorable: z.boolean().optional(),
});
export type SnapshotSummary = z.infer<typeof SnapshotSummarySchema>;

export const FactoryCommitSectionSchema = z.enum(["sandboxes", "snapshots"]);
export type FactoryCommitSection = z.infer<typeof FactoryCommitSectionSchema>;

export const FactoryCommitDetailsSchema = z.object({
  sha: z.string(),
  short: z.string(),
  message: z.string(),
  committed_at: z.string(),
  url: z.string(),
});
export type FactoryCommitDetails = z.infer<typeof FactoryCommitDetailsSchema>;

export const FactoryRevisionComparisonSchema = z.object({
  state: z.enum(["up_to_date", "behind", "ahead", "diverged", "unavailable"]),
  behind_main: z.number().int(),
  ahead_of_main: z.number().int(),
  commit: FactoryCommitDetailsSchema.nullable().optional(),
  error: z.string().nullable().optional(),
});
export type FactoryRevisionComparison = z.infer<typeof FactoryRevisionComparisonSchema>;

/** Saved commit status for one page section; reads never contact GitHub. */
export const FactoryCommitStatusViewSchema = z.object({
  section: FactoryCommitSectionSchema.optional(),
  configured: z.boolean().optional(),
  available: z.boolean().optional(),
  repository: z.string().nullable().optional(),
  checked_at: z.string().nullable().optional(),
  attempted_at: z.string().nullable().optional(),
  error: z.string().nullable().optional(),
  main: FactoryCommitDetailsSchema.nullable().optional(),
  revisions: z.record(z.string(), FactoryRevisionComparisonSchema).optional().default({}),
});
export type FactoryCommitStatusView = z.infer<typeof FactoryCommitStatusViewSchema>;

export const FactoryCommitStatusesSchema = z.object({
  sandboxes: FactoryCommitStatusViewSchema,
  snapshots: FactoryCommitStatusViewSchema,
});
export type FactoryCommitStatuses = z.infer<typeof FactoryCommitStatusesSchema>;

export function isSnapshotRestorable(snapshot: {
  launch_config?: SandboxLaunchConfig | null;
  restorable?: boolean;
} | null | undefined): boolean {
  if (!snapshot || snapshot.restorable === false) return false;
  return SandboxLaunchConfigSchema.safeParse(snapshot.launch_config).success;
}

export const FreshSandboxLaunchPayloadSchema = z
  .object({
    mode: z.enum(["repo", "standalone"]).default("repo"),
    repo: z.string().nullable().optional(),
    github_branch: z.string().default("main"),
    testing: z.boolean().default(false),
    name: z.string().nullable().optional(),
    t3_connect: z.boolean().default(false),
  })
  .extend(LaunchOptionValuesSchema.shape)
  .extend({
    vm: z.boolean().default(true),
    memory: z.number().int().nullable().optional(),
    no_cloudflare: z.boolean().default(false),
    modal: z.boolean().default(false),
    sops: z.boolean().default(false),
    full_clone: z.boolean().default(false),
  });
export type FreshSandboxLaunchPayload = z.infer<typeof FreshSandboxLaunchPayloadSchema>;

export const SnapshotLaunchPayloadSchema = z
  .object({
    name: z.string().default("resumed-sandbox"),
    testing: z.boolean().optional(),
  })
  .extend(LaunchOptionValuesSchema.shape);
export type SnapshotLaunchPayload = z.infer<typeof SnapshotLaunchPayloadSchema>;

export const LaunchResponseSchema = z.object({
  sandbox_id: z.string(),
  app_name: z.string(),
  sandbox_name: z.string(),
  backend: z.enum(["modal", "openshell", "docker"]).optional(),
  software_factory_commit: z.string().nullable().optional(),
  device_id: z.string().nullable().optional(),
  device_name: z.string().nullable().optional(),
  ssh_info: z.tuple([z.string(), z.number().int()]).nullable().optional(),
  ssh_command: z.string().nullable().optional(),
  ssh_config: z.string().nullable().optional(),
  metro_url: z.string().nullable().optional(),
  metro_port: z.number().int().nullable().optional(),
  t3_url: z.string().nullable().optional(),
  t3_port: z.number().int().nullable().optional(),
  t3_pair_url: z.string().nullable().optional(),
  device_port: z.number().int().nullable().optional(),
  t3_qr_code: z.string().nullable().optional(),
  providers: z.record(z.string(), z.string()).optional(),
  sign_ins: z.array(z.object({
    provider: z.string(),
    sign_in_id: z.string().nullable(),
    name: z.string().nullable(),
    reason: z.string().nullable(),
    account_id: z.string().nullish(),
    account_name: z.string().nullish(),
    primary: z.boolean().nullish(),
    instance_id: z.string().nullish(),
  })).optional(),
  t3_persist: z.boolean().optional().default(false),
  t3_connect: T3ConnectLinkSchema.nullable().optional(),
  expires_at: z.string().nullable().optional(),
  xfce_url: z.string().nullable().optional(),
  xfce_port: z.number().int().nullable().optional(),
  xfce_password: z.string().nullable().optional(),
  memory_gb: z.number().int().nullable().optional(),
  cloudflare_enabled: z.boolean().optional().default(true),
  sops_enabled: z.boolean().optional().default(false),
  is_vm: z.boolean().optional().default(false),
  launch_config_recorded: z.boolean().optional(),
  launch_config_warning: z.string().nullable().optional(),
});
export type LaunchResponse = z.infer<typeof LaunchResponseSchema>;

export const ProviderAttachmentSchema = z.object({
  attachment: z.enum(["host-sign-in", "host-accounts", "host-key", "manual"]),
  name: z.string().nullable().optional(),
  accounts: z.number().int().optional(),
});
export type ProviderAttachment = z.infer<typeof ProviderAttachmentSchema>;

export const ProviderPlanPreviewSchema = z.object({
  providers: z.record(z.string(), ProviderAttachmentSchema),
});
export type ProviderPlanPreview = z.infer<typeof ProviderPlanPreviewSchema>;

export const FreshLaunchStreamEventSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("started"),
    launch_id: z.string(),
    /** API base the launch can be resumed and cancelled under; defaults by backend. */
    launch_api: z.string().nullable().optional(),
  }),
  z.object({ type: z.literal("log"), message: z.string() }),
  z.object({ type: z.literal("done"), response: LaunchResponseSchema }),
  z.object({ type: z.literal("error"), detail: z.string() }),
  z.object({ type: z.literal("cancelled"), detail: z.string().optional() }),
  z.object({ type: z.literal("cleanup_pending"), detail: z.string().optional() }),
]);
export type FreshLaunchStreamEvent = z.infer<typeof FreshLaunchStreamEventSchema>;
