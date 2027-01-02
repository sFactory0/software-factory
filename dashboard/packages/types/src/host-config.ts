import { z } from "zod";

/** Where a Host Configuration value comes from: imported once from the environment, saved here, or a built-in default. */
export const HostConfigSourceSchema = z.enum(["imported", "saved", "default"]);
export type HostConfigSource = z.infer<typeof HostConfigSourceSchema>;

/**
 * One registered Host Configuration key as `/api/host-config` returns it. A setting carries its
 * `value`; a Connection (secret) carries only a masked `hint` and never its value (ADR 0130).
 */
export const HostConfigItemSchema = z.object({
  key: z.string(),
  label: z.string(),
  type: z.string(),
  secret: z.boolean(),
  exportable: z.boolean(),
  /** Where the dashboard edits it: Host defaults, Connections, or Providers (Advanced). */
  section: z.enum(["general", "connections", "providers"]).optional(),
  configured: z.boolean(),
  source: HostConfigSourceSchema.nullable(),
  updated_at: z.string().nullable(),
  /** True when the backend manages the value and generic save/remove routes refuse it. */
  managed: z.boolean().optional(),
  value: z.string().nullable().optional(),
  hint: z.string().nullable().optional(),
  /** A non-secret value derived from a saved secret, such as an age public key. */
  public_key: z.string().nullable().optional(),
  /** OpenSSH SHA256 fingerprint for a sandbox SSH public key. */
  fingerprint: z.string().nullable().optional(),
  /** The sandbox type a resource limit applies to (Host Defaults → Sandbox resources); null for other settings. */
  sandbox_type: z.string().nullable().optional(),
  /** The values a choice setting accepts, in display order. */
  options: z.array(z.object({ value: z.string(), label: z.string() })).optional(),
});
export type HostConfigItem = z.infer<typeof HostConfigItemSchema>;

export const HostConfigViewSchema = z.object({
  settings: z.array(HostConfigItemSchema),
  credentials: z.array(HostConfigItemSchema),
});
export type HostConfigView = z.infer<typeof HostConfigViewSchema>;

export const HostConfigSaveResponseSchema = z.object({ item: HostConfigItemSchema });
export const HostConfigRemoveResponseSchema = z.object({
  removed: z.boolean(),
  item: HostConfigItemSchema,
});
export const HostConfigSshKeyRotateResponseSchema = z.object({
  item: HostConfigItemSchema,
  private_key: z.string(),
});
export type HostConfigSshKeyRotateResponse = z.infer<typeof HostConfigSshKeyRotateResponseSchema>;
