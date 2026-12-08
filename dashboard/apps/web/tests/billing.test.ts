import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BillingSummaryResponse } from "@dashboard/types";
import { MonthlyCreditsView } from "@/components/monthly-credits";
import { BillingSummaryController, billingPeriod } from "@/lib/billing";

const now = () => new Date("2026-11-30T10:00:00Z");
function payload(credits = 14.8): BillingSummaryResponse {
  return {
    cycle_start: "2026-11-01T00:00:00+00:00", cycle_end: "2026-12-01T00:00:00+00:00",
    workspaces: [{
      workspace_name: "shared", profiles: ["a", "b"],
      cycle_start: "2026-11-01T00:00:00+00:00", cycle_end: "2026-12-01T00:00:00+00:00",
      metered_cost_usd: 15.16472681, credits_applied_usd: credits,
      fetched_at: "2026-11-30T09:00:00Z", stale: false, error: null,
    }],
  };
}

afterEach(() => vi.useRealTimers());

describe("workspace billing request lifecycle", () => {
  it("requests the selected profile only on explicit load, without polling", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(Response.json(payload()));
    const controller = new BillingSummaryController("a / manual", fetcher, now);
    expect(fetcher).not.toHaveBeenCalled();
    await controller.refresh();
    expect(fetcher.mock.calls[0][0]).toBe("/api/billing/summary?profile=a+%2F+manual");
    expect(fetcher.mock.calls[0][1]?.cache).toBe("no-store");
    await vi.advanceTimersByTimeAsync(300_000);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(controller.getSnapshot().data?.workspaces[0].credits_applied_usd).toBe(14.8);
    controller.dispose();
  });

  it("retains last-good values and their original timestamp after transport failure", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(payload()))
      .mockRejectedValueOnce(new Error("private upstream text"));
    const controller = new BillingSummaryController("failure-case", fetcher, now);
    await controller.refresh();
    await controller.refresh();
    const state = controller.getSnapshot();
    expect(state.loading).toBe(false);
    expect(state.error).not.toContain("private");
    expect(state.data?.workspaces[0]).toMatchObject({
      metered_cost_usd: 15.16472681, credits_applied_usd: 14.8,
      stale: true, fetched_at: "2026-11-30T09:00:00Z",
    });
    // A revisit to the same scope retains its last snapshot, but another profile cannot see it.
    expect(new BillingSummaryController("failure-case", fetcher, now).getSnapshot().data).not.toBeNull();
    expect(new BillingSummaryController("different-profile", fetcher, now).getSnapshot().data).toBeNull();
  });

  it("does not reuse the previous month's usage on a failed refresh", async () => {
    let date = now();
    const fetcher = vi.fn<typeof fetch>().mockResolvedValueOnce(Response.json(payload()))
      .mockRejectedValueOnce(new Error("offline"));
    const controller = new BillingSummaryController("rollover", fetcher, () => date);
    await controller.refresh();
    date = new Date("2026-12-01T00:00:00Z");
    await controller.refresh();
    expect(controller.getSnapshot().data).toBeNull();
    expect(controller.getSnapshot().error).toBeTruthy();
  });

  it("ignores an obsolete response even when fetch ignores cancellation", async () => {
    let release!: (response: Response) => void;
    const fetcher = vi.fn<typeof fetch>()
      .mockImplementationOnce(() => new Promise((resolve) => { release = resolve; }))
      .mockResolvedValueOnce(Response.json(payload(20)));
    const controller = new BillingSummaryController("race", fetcher, now);
    const oldRequest = controller.refresh();
    await controller.refresh();
    release(Response.json(payload(5)));
    await oldRequest;
    expect(controller.getSnapshot().data?.workspaces[0].credits_applied_usd).toBe(20);
    expect(fetcher.mock.calls[0][1]?.signal?.aborted).toBe(true);
  });

  it("discards responses after the selection has unmounted", async () => {
    let release!: (response: Response) => void;
    const fetcher = vi.fn<typeof fetch>().mockImplementation(() => new Promise((resolve) => { release = resolve; }));
    const controller = new BillingSummaryController("unmounted", fetcher, now);
    const request = controller.refresh();
    controller.dispose();
    release(Response.json(payload()));
    await request;
    expect(controller.getSnapshot().data).toBeNull();
  });

  it.each([Response.json({ unexpected: true }), new Response(null, { status: 403 })])(
    "rejects malformed and failed API responses without inventing balances", async (response) => {
      const fetcher = vi.fn<typeof fetch>().mockResolvedValue(response);
      const controller = new BillingSummaryController(`invalid-${response.status}`, fetcher, now);
      await controller.refresh();
      expect(controller.getSnapshot().data).toBeNull();
      expect(controller.getSnapshot().error).toBeTruthy();
    },
  );
});

describe("modal workspace usage cards", () => {
  it("shows API-reported usage and credits, alias labels, the API limitation, and UTC month dates", () => {
    const html = renderToStaticMarkup(createElement(MonthlyCreditsView, {
      data: payload(0), loading: false, error: null, onRefresh() {},
    }));
    expect(html).toContain("Modal Workspace usage");
    expect(html).toContain("Recorded usage");
    expect(html).toContain("Credits applied");
    expect(html).toContain("may be delayed");
    expect(html).toContain("Remaining credits are unavailable");
    expect(html).toContain("does not expose the remaining credit balance");
    expect(html).toContain("Modal Profiles: a, b");
    expect(html).toContain("$15.16");
    expect(html).toContain("$0.00");
    expect(html).toContain("Nov 1, 2026 – Nov 30, 2026 · UTC");
    expect(html).toContain("Usage recorded so far");
    expect(html).toContain("Last updated");
    expect(html).toContain("https://modal.com/settings/usage");
    expect(html).toContain("Refresh usage");
    expect(html).not.toContain("Starter credit estimate");
    expect(html).not.toContain("Assumes $30");
    expect(html).not.toContain("$30.00");
    expect(html).not.toContain("Estimated remaining");
  });

  it("keeps workspaces separate and marks retained values stale", () => {
    const data = payload();
    data.workspaces[0].stale = true;
    data.workspaces[0].error = "Refresh failed";
    data.workspaces.push({ ...data.workspaces[0], workspace_name: "other", profiles: ["c"],
      metered_cost_usd: null, credits_applied_usd: null, stale: false });
    const html = renderToStaticMarkup(createElement(MonthlyCreditsView, {
      data, loading: false, error: null, onRefresh() {},
    }));
    expect(html.match(/<article/g)).toHaveLength(2);
    expect(html).toContain("Stale · last successful values");
    expect(html).toContain("Unavailable");
    expect(html).toContain('role="alert"');
    expect(html).not.toContain("$0.00");
  });

  it("formats exclusive month ends through December and leap February", () => {
    expect(billingPeriod("2026-12-01T00:00:00Z", "2027-01-01T00:00:00Z")).toBe("Dec 1, 2026 – Dec 31, 2026 · UTC");
    expect(billingPeriod("2028-02-01T00:00:00Z", "2028-03-01T00:00:00Z")).toBe("Feb 1, 2028 – Feb 29, 2028 · UTC");
  });
});
