import { z } from "zod";

export const DockerCreditBalanceSchema = z.object({
  balance_key: z.string().nullable(),
  name: z.string().nullable(),
  remaining: z.number().finite().nonnegative().nullable(),
  currency: z.string().nullable(),
});
export type DockerCreditBalance = z.infer<typeof DockerCreditBalanceSchema>;

/** Bounded account-wide summary returned by `GET /api/docker-usage`. */
export const DockerUsageSummarySchema = z.object({
  account_name: z.string().nullable(),
  currency: z.string().nullable(),
  recorded_usage: z.number().finite().nonnegative().nullable(),
  credits_applied: z.number().finite().nonnegative().nullable(),
  period_start: z.string().nullable(),
  period_end: z.string().nullable(),
  credit_balances: z.array(DockerCreditBalanceSchema).default([]),
});
export type DockerUsageSummary = z.infer<typeof DockerUsageSummarySchema>;

export const DockerUsageSchema = z.object({
  connected: z.boolean(),
  account_name: z.string().nullable(),
  available: z.boolean(),
  data: DockerUsageSummarySchema.nullable(),
  refreshed_at: z.string().nullable(),
  attempted_at: z.string().nullable(),
  error: z.string().nullable(),
});
export type DockerUsage = z.infer<typeof DockerUsageSchema>;
