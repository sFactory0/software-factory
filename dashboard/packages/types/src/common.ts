import { z } from "zod";

export const HealthCheckResponseSchema = z.object({
  status: z.enum(["ok", "degraded", "error"]),
  uptime: z.number(),
  timestamp: z.string(),
  environment: z.string(),
  apps_base_domain: z.string().nullable().optional(),
  dashboard_commit: z.string().nullable().optional(),
  instance_role: z.enum(["live", "staging"]).optional(),
});
export type HealthCheckResponse = z.infer<typeof HealthCheckResponseSchema>;

export const VersionInfoSchema = z.object({
  commit: z.string(),
  commit_short: z.string(),
  ref: z.string(),
  dirty: z.boolean(),
});
export type VersionInfo = z.infer<typeof VersionInfoSchema>;

export const ProfileInfoSchema = z.object({
  name: z.string(),
  active: z.boolean().optional().default(false),
  environment: z.string().optional(),
});
export type ProfileInfo = z.infer<typeof ProfileInfoSchema>;
