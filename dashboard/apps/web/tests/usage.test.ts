import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { UsageBucket, UsageReport } from "@dashboard/types";
import { UsageView } from "@/components/usage-view";
import {
  filterUsageBuckets,
  formatTokenCount,
  shiftDay,
  summarizeUsage,
  todayInZone,
  usageBreakdown,
  usageDailySeries,
  usageRangeBounds,
} from "@/lib/usage";

const TODAY = todayInZone("UTC");

function bucket(
  provider: string,
  model: string,
  day: string,
  tokens: { input?: number; cached?: number; creation?: number; output?: number; reasoning?: number } = {},
  cost = 0.01,
): UsageBucket {
  return {
    provider,
    model,
    day,
    totals: {
      input_tokens: tokens.input ?? 10,
      cached_input_tokens: tokens.cached ?? 20,
      cache_creation_tokens: tokens.creation ?? 0,
      output_tokens: tokens.output ?? 5,
      reasoning_tokens: tokens.reasoning ?? 0,
    },
    cost_usd: cost,
    records: 1,
    unpriced_records: 0,
    unpriced_tokens: 0,
  };
}

const buckets = [
  bucket("codex", "gpt-6.2-sol", TODAY, {}, 0.02),
  bucket("codex", "gpt-6.1-sol", shiftDay(TODAY, -1), { input: 1 }, 0.005),
  bucket("claude", "claude-haiku-5-5", TODAY, { cached: 40 }, 0.01),
];

function report(items: UsageBucket[] = buckets): UsageReport {
  return {
    schema_version: 1,
    generated_at: "2026-12-07T12:00:00Z",
    time_zone: "UTC",
    layout: "records-1",
    buckets: items,
  };
}

function render(items: UsageBucket[], extra: Partial<Parameters<typeof UsageView>[0]> = {}) {
  return renderToStaticMarkup(
    createElement(UsageView, {
      report: report(items),
      error: null,
      loading: false,
      refreshing: false,
      timeZone: "UTC",
      onRefresh: () => {},
      ...extra,
    }),
  );
}

describe("usage calendar ranges", () => {
  it("uses the report time zone for Today", () => {
    const lateUtc = new Date("2026-12-07T23:30:00Z");
    expect(todayInZone("UTC", lateUtc)).toBe("2026-12-07");
    expect(todayInZone("Asia/Kolkata", lateUtc)).toBe("2026-12-08");
  });

  it("moves calendar days across month and year boundaries", () => {
    expect(shiftDay("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftDay("2026-03-01", -1)).toBe("2026-02-28");
  });

  it("builds inclusive periods and swaps a reversed custom range", () => {
    expect(usageRangeBounds("today", "UTC", { now: new Date("2026-12-07T12:00:00Z") })).toEqual({
      from: "2026-12-07",
      to: "2026-12-07",
    });
    expect(usageRangeBounds("7d", "UTC", { now: new Date("2026-12-07T12:00:00Z") })).toEqual({
      from: "2026-12-01",
      to: "2026-12-07",
    });
    expect(usageRangeBounds("30d", "UTC", { now: new Date("2026-12-07T12:00:00Z") })).toEqual({
      from: "2026-11-08",
      to: "2026-12-07",
    });
    expect(usageRangeBounds("all", "UTC")).toEqual({ from: null, to: null });
    expect(
      usageRangeBounds("custom", "UTC", { customFrom: "2026-12-07", customTo: "2026-12-01" }),
    ).toEqual({ from: "2026-12-01", to: "2026-12-07" });
  });
});

describe("usage aggregation", () => {
  it("filters inclusively by day, provider, and model", () => {
    expect(
      filterUsageBuckets(buckets, {
        from: shiftDay(TODAY, -1),
        to: TODAY,
        provider: "codex",
        model: "all",
      }),
    ).toHaveLength(2);
    expect(
      filterUsageBuckets(buckets, {
        from: TODAY,
        to: TODAY,
        provider: "all",
        model: "claude-haiku-5-5",
      }).map((item) => item.provider),
    ).toEqual(["claude"]);
    expect(
      filterUsageBuckets(buckets, {
        from: shiftDay(TODAY, 1),
        to: shiftDay(TODAY, 2),
        provider: "all",
        model: "all",
      }),
    ).toEqual([]);
  });

  it("sums every token category and T3-reported cost", () => {
    const summary = summarizeUsage(buckets);
    expect(summary.totals).toEqual({
      input_tokens: 21,
      cached_input_tokens: 80,
      cache_creation_tokens: 0,
      output_tokens: 15,
      reasoning_tokens: 0,
    });
    expect(summary.costUsd).toBeCloseTo(0.035, 9);
    expect(summary.records).toBe(3);
  });

  it("groups provider subtotals and models by token volume", () => {
    const breakdown = usageBreakdown(buckets);
    expect(breakdown.map((item) => item.provider)).toEqual(["codex", "claude"]);
    expect(breakdown[0].models.map((item) => item.model)).toEqual(["gpt-6.2-sol", "gpt-6.1-sol"]);
    expect(breakdown[0].totals.input_tokens).toBe(11);
    expect(breakdown[0].models[0].costUsd).toBeCloseTo(0.02, 9);
  });

  it("fills days without usage so the trend has no gaps", () => {
    const series = usageDailySeries(buckets, { from: shiftDay(TODAY, -2), to: TODAY });
    expect(series.map((point) => point.day)).toEqual([
      shiftDay(TODAY, -2),
      shiftDay(TODAY, -1),
      TODAY,
    ]);
    expect(series[0].records).toBe(0);
    expect(series[2].records).toBe(2);
  });

  it("formats compact token counts", () => {
    expect(formatTokenCount(999)).toBe("999");
    expect(formatTokenCount(1500)).toBe("1.5k");
    expect(formatTokenCount(2_000_000)).toBe("2M");
  });
});

describe("usage page presentation", () => {
  it("shows the summary, provider/model breakdown, and cost meaning", () => {
    const page = render(buckets);
    expect(page).toContain("T3 Code Usage");
    expect(page).toContain("T3-reported cost");
    expect(page).toContain("$0.03");
    expect(page).toContain("codex");
    expect(page).toContain("gpt-6.2-sol");
    expect(page).toContain("claude-haiku-5-5");
    expect(page).toContain("Input means uncached input.");
    expect(page).toContain("Records counted by T3 Code");
    expect(page).toContain('aria-pressed="true"');
    expect(page).toContain("Calculated");
    expect(page).toContain("2026");
  });

  it("keeps the previous report visible with a refresh error", () => {
    const page = render(buckets, { error: "Usage report refresh failed: T3 exited" });
    expect(page).toContain('role="alert"');
    expect(page).toContain("Usage report refresh failed: T3 exited");
    expect(page).toContain("Showing the previous report.");
    expect(page).toContain("gpt-6.2-sol");
  });

  it("distinguishes an empty host store from an empty filter result", () => {
    expect(render([])).toContain("No T3 Code usage has been recorded on the Factory Host yet.");
    expect(render([bucket("codex", "gpt-6.2-sol", shiftDay(TODAY, -10))])).toContain(
      "No usage matches these filters.",
    );
  });

  it("shows first-load progress without an error", () => {
    const page = renderToStaticMarkup(
      createElement(UsageView, {
        report: null,
        error: null,
        loading: true,
        refreshing: true,
        timeZone: "UTC",
        onRefresh: () => {},
      }),
    );
    expect(page).toContain("Calculating the first usage report");
    expect(page).not.toContain('role="alert"');
  });
});
