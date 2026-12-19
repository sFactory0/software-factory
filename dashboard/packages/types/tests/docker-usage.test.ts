import { describe, expect, it } from "vitest";
import { DockerUsageSchema } from "../src/index";

describe("DockerUsageSchema", () => {
  it("parses the saved Docker Cloud usage snapshot and keeps missing balances separate", () => {
    const parsed = DockerUsageSchema.parse({
      connected: true,
      account_name: "octocat",
      available: true,
      data: {
        account_name: "octocat",
        currency: "USD",
        recorded_usage: 15.1647,
        credits_applied: 1.25,
        period_start: "2026-12-01T00:00:00Z",
        period_end: "2027-01-01T00:00:00Z",
        credit_balances: [
          { balance_key: "compute", name: "Compute credit", remaining: 12.5, currency: "USD" },
          { balance_key: "promo", name: "Promo credit", remaining: null, currency: "EUR" },
        ],
      },
      refreshed_at: "2026-12-18T10:00:00+00:00",
      attempted_at: "2026-12-18T10:00:00+00:00",
      error: null,
    });

    expect(parsed.data?.recorded_usage).toBe(15.1647);
    expect(parsed.data?.credit_balances).toHaveLength(2);
    expect(parsed.data?.credit_balances[1].remaining).toBeNull();
  });

  it("marks invalid billing dates unavailable instead of rejecting the saved snapshot", () => {
    const parsed = DockerUsageSchema.parse({
      connected: true,
      account_name: "octocat",
      available: true,
      data: {
        account_name: "octocat",
        currency: "USD",
        recorded_usage: 15.1647,
        credits_applied: 1.25,
        period_start: "not-a-date",
        period_end: "2026-13-40T00:00:00Z",
        credit_balances: [],
      },
      refreshed_at: "also-not-a-date",
      attempted_at: "2026-12-18T10:00:00+00:00",
      error: null,
    });

    expect(parsed.data?.period_start).toBeNull();
    expect(parsed.data?.period_end).toBeNull();
    expect(parsed.data?.recorded_usage).toBe(15.1647);
    expect(parsed.refreshed_at).toBeNull();
    expect(parsed.attempted_at).toBe("2026-12-18T10:00:00+00:00");
  });

  it("defaults a missing balance list and rejects invalid usage figures", () => {
    const parsed = DockerUsageSchema.parse({
      connected: true,
      account_name: null,
      available: false,
      data: {
        account_name: null,
        currency: null,
        recorded_usage: null,
        credits_applied: null,
        period_start: null,
        period_end: null,
      },
      refreshed_at: null,
      attempted_at: null,
      error: "No Docker Cloud usage has been refreshed yet. Click Refresh.",
    });
    expect(parsed.data?.credit_balances).toEqual([]);
    expect(parsed.connected).toBe(true);

    expect(DockerUsageSchema.safeParse({
      ...parsed,
      connected: false,
      data: { ...parsed.data, recorded_usage: -1 },
    }).success).toBe(false);
    expect(DockerUsageSchema.safeParse({ connected: true }).success).toBe(false);
  });
});
