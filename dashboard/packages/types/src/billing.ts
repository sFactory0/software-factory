import { z } from "zod";

export const WorkspaceBillingUsageSchema = z.object({
  workspace_name: z.string().nullable(),
  profiles: z.array(z.string()),
  cycle_start: z.string().datetime({ offset: true }),
  cycle_end: z.string().datetime({ offset: true }),
  metered_cost_usd: z.number().finite().nonnegative().nullable(),
  credits_applied_usd: z.number().finite().nonnegative().nullable(),
  fetched_at: z.string().datetime({ offset: true }).nullable(),
  stale: z.boolean(),
  error: z.string().nullable(),
});
export type WorkspaceBillingUsage = z.infer<typeof WorkspaceBillingUsageSchema>;

export const BillingSummaryResponseSchema = z.object({
  cycle_start: z.string().datetime({ offset: true }),
  cycle_end: z.string().datetime({ offset: true }),
  workspaces: z.array(WorkspaceBillingUsageSchema),
});
export type BillingSummaryResponse = z.infer<typeof BillingSummaryResponseSchema>;
