import { z } from "zod";

/** One confirmed Factory Host public key, identified only by type and SHA256 fingerprint in the Dashboard. */
export const FactoryHostKeySchema = z.object({
  key_type: z.string(),
  fingerprint: z.string(),
});
export type FactoryHostKey = z.infer<typeof FactoryHostKeySchema>;

/**
 * The saved Factory Host connection (ADR 0185). It never carries the private key: only a masked hint when one is
 * saved. `source` is `saved` for the Dashboard connection, `bootstrap` while the `.env` values are still in use.
 */
export const FactoryHostViewSchema = z.object({
  configured: z.boolean(),
  source: z.enum(["saved", "bootstrap"]).nullable(),
  host: z.string().nullable(),
  user: z.string().nullable(),
  port: z.string().nullable(),
  private_key_hint: z.string().nullable(),
  keys: z.array(FactoryHostKeySchema),
  activated_at: z.string().nullable(),
  verified_at: z.string().nullable(),
});
export type FactoryHostView = z.infer<typeof FactoryHostViewSchema>;

/** An on-demand candidate loaded from the saved environment; the private key never appears, only a masked hint. */
export const FactoryHostCandidateSchema = z.object({
  source: z.literal("project-store"),
  host: z.string(),
  user: z.string(),
  port: z.string(),
  private_key_hint: z.string().nullable(),
  key_available: z.boolean(),
  detail: z.string(),
  warning: z.string().nullable(),
});
export type FactoryHostCandidate = z.infer<typeof FactoryHostCandidateSchema>;

export const FactoryHostProbeSchema = z.object({
  host: z.string(),
  port: z.string(),
  keys: z.array(FactoryHostKeySchema),
  detail: z.string(),
});
export type FactoryHostProbe = z.infer<typeof FactoryHostProbeSchema>;

export const FactoryHostDeploymentSchema = z.object({
  synced: z.boolean(),
  state: z.enum(["synced", "refused", "unavailable"]),
  detail: z.string(),
});
export type FactoryHostDeployment = z.infer<typeof FactoryHostDeploymentSchema>;

export const FactoryHostActivateSchema = z.object({
  item: FactoryHostViewSchema,
  deployment: FactoryHostDeploymentSchema,
});
export type FactoryHostActivate = z.infer<typeof FactoryHostActivateSchema>;

export const FactoryHostTestSchema = z.object({
  ok: z.boolean(),
  detail: z.string(),
});
export type FactoryHostTest = z.infer<typeof FactoryHostTestSchema>;
