import { z } from "zod";

export const DockerCreditBalanceSchema = z.object({
  balance_key: z.string().nullable(),
  name: z.string().nullable(),
  remaining: z.number().finite().nonnegative().nullable(),
  currency: z.string().nullable(),
});
export type DockerCreditBalance = z.infer<typeof DockerCreditBalanceSchema>;

const DockerTimestampSchema = z.string().datetime({ offset: true }).nullable().catch(null);

/** Fixed-shape account-wide summary returned by `GET /api/docker-usage`, keeping every reported credit balance. */
export const DockerUsageSummarySchema = z.object({
  currency: z.string().nullable(),
  recorded_usage: z.number().finite().nonnegative().nullable(),
  credits_applied: z.number().finite().nonnegative().nullable(),
  period_start: DockerTimestampSchema,
  period_end: DockerTimestampSchema,
  credit_balances: z.array(DockerCreditBalanceSchema).default([]),
});
export type DockerUsageSummary = z.infer<typeof DockerUsageSummarySchema>;

export const DockerUsageSchema = z.object({
  connected: z.boolean(),
  account_name: z.string().nullable(),
  available: z.boolean(),
  data: DockerUsageSummarySchema.nullable(),
  refreshed_at: DockerTimestampSchema,
  attempted_at: DockerTimestampSchema,
  error: z.string().nullable(),
});
export type DockerUsage = z.infer<typeof DockerUsageSchema>;
