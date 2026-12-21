import { z } from "zod";

/**
 * One credential name of the Factory Backend's map, as the credential health route reports it (ADR 0227). Labels and
 * enum values only: a credential value, a masked hint or a `.env` line never appears in this shape.
 */
export const CredentialHealthItemSchema = z.object({
  group: z.string(),
  label: z.string(),
  state: z.enum(["set", "unset", "pinned", "unpinned", "unknown"]),
  ok: z.boolean(),
  origin: z.enum(["saved", "environment", "dashboard", "default", "derived"]).nullable(),
  probe: z.enum(["not-run", "accepted", "rejected", "unreachable", "not-checked"]).nullable(),
});
export type CredentialHealthItem = z.infer<typeof CredentialHealthItemSchema>;

/**
 * `GET /api/host-config/credential-health` (saved status, `probe_run` false) and its explicit Refresh
 * `POST /api/host-config/credential-health/refresh` (`probe_run` true after one Resource Plane call).
 */
export const CredentialHealthReportSchema = z.object({
  probe_run: z.boolean(),
  needs_attention: z.number().int().nonnegative(),
  items: z.array(CredentialHealthItemSchema),
});
export type CredentialHealthReport = z.infer<typeof CredentialHealthReportSchema>;
