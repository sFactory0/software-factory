import { z } from "zod";

/** The Factory Host's one Vercel connection, from `GET /api/vercel/connection`. */
export const VercelTeamSchema = z.object({
  id: z.string(),
  slug: z.string().nullable().optional(),
  name: z.string().nullable().optional(),
});

export const VercelAccountSchema = z.object({
  id: z.string(),
  name: z.string().nullable().optional(),
  email: z.string().nullable().optional(),
});

export const VercelSignInAttemptSchema = z.object({
  status: z.string(),
  detail: z.string().nullable().optional(),
  user_code: z.string().nullable().optional(),
  verification_uri: z.string().nullable().optional(),
  verification_uri_complete: z.string().nullable().optional(),
  expires_at: z.number().nullable().optional(),
});

export const VercelConnectionSchema = z.object({
  connected: z.boolean(),
  account: VercelAccountSchema.nullable().optional(),
  team: VercelTeamSchema.nullable().optional(),
  teams: z.array(VercelTeamSchema).optional().default([]),
  attempt: VercelSignInAttemptSchema.nullable().optional(),
  error: z.string().nullable().optional(),
});

export const VercelUsageSummarySchema = z.object({
  period_start: z.string().nullable().optional(),
  period_end: z.string().nullable().optional(),
  scope_label: z.string().nullable().optional(),
  currency: z.string().nullable().optional(),
  available: z.boolean().optional().default(false),
  billed: z.record(z.string(), z.number().nullable()).optional().default({}),
  effective: z.record(z.string(), z.number().nullable()).optional().default({}),
  daily: z.array(z.object({
    date: z.string(),
    billed: z.number(),
    effective: z.number(),
  })).optional().default([]),
  services: z.array(z.object({
    name: z.string(),
    billed: z.number(),
    effective: z.number(),
    quantity: z.number().nullable().optional(),
    unit: z.string().nullable().optional(),
  })).optional().default([]),
  commitments: z.array(z.object({
    category: z.string().nullable().optional(),
    type: z.string().nullable().optional(),
    cost: z.number().nullable().optional(),
    quantity: z.number().nullable().optional(),
    unit: z.string().nullable().optional(),
    period_start: z.string().nullable().optional(),
    period_end: z.string().nullable().optional(),
    description: z.string().nullable().optional(),
  })).optional().default([]),
});

export const VercelUsageSchema = z.object({
  dataset: z.string().optional().default("vercel-usage"),
  scope: z.string().optional().default("personal"),
  connected: z.boolean().optional().default(false),
  scope_label: z.string().nullable().optional(),
  available: z.boolean().optional().default(false),
  data: VercelUsageSummarySchema.nullable().optional(),
  refreshed_at: z.string().nullable().optional(),
  attempted_at: z.string().nullable().optional(),
  error: z.string().nullable().optional(),
});

export type VercelTeam = z.infer<typeof VercelTeamSchema>;
export type VercelAccount = z.infer<typeof VercelAccountSchema>;
export type VercelSignInAttempt = z.infer<typeof VercelSignInAttemptSchema>;
export type VercelConnection = z.infer<typeof VercelConnectionSchema>;
export type VercelUsageSummary = z.infer<typeof VercelUsageSummarySchema>;
export type VercelUsage = z.infer<typeof VercelUsageSchema>;
