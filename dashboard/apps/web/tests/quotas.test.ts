import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { QuotaState } from "@dashboard/types";

const context = vi.hoisted(() => ({ state: null as QuotaState | null, error: null as string | null,
  busy: false, refreshing: false, reload: vi.fn(), run: vi.fn(), setEnabled: vi.fn(), setHistoryPage: vi.fn() }));
vi.mock("@/components/quota-provider", () => ({ useQuotas: () => context }));
vi.mock("@/components/dashboard-provider", () => ({ useDashboard: () => ({ searchQuery: "" }) }));
import QuotasPage from "@/app/quotas/page";
import { QuotaIndicator } from "@/components/quota-indicator";

describe("quota observations and errors", () => {
  it("shows an unavailable API without fabricating numbers", () => {
    context.state = null;
    context.error = "Control plane unavailable";
    const page = renderToStaticMarkup(createElement(QuotasPage));
    expect(page).toContain("Control plane unavailable");
    expect(page).toContain("text-error");
    expect(page).not.toContain("danger");
    expect(page).not.toContain("100.0%");
    const indicator = renderToStaticMarkup(createElement(QuotaIndicator));
    expect(indicator).toContain("Quotas unavailable");
    expect(indicator).toContain("Quotas off");
    expect(indicator).toContain("bg-error");
    expect(indicator).not.toContain("bg-danger");
  });

  it("shows independent windows alongside per-profile fetch errors", () => {
    context.error = null;
    context.state = { enabled: true, active_run: null, last_run: null, history: [],
      history_page: 1, history_page_size: 20, history_total: 0, settings_history: [], profiles: [
      { provider: "antigravity", profile: "custom", checked_at: "2026-11-27T15:00:00Z",
        quota: { five_hour: { remaining_pct: 80, reset_at: null }, weekly: { remaining_pct: 7, reset_at: null } },
        last_ping_at: null, action: "check_only", error: null },
      { provider: "codex", profile: "B", checked_at: null, quota: null,
        last_ping_at: null, action: "error", error: "Weekly quota unavailable" },
      { provider: "claude", profile: "B", checked_at: "2026-11-27T15:00:00Z",
        quota: { five_hour: { remaining_pct: 95, reset_at: null }, weekly: { remaining_pct: 42, reset_at: null } },
        last_ping_at: null, action: "check_only", error: null },
    ] };
    const page = renderToStaticMarkup(createElement(QuotasPage));
    expect(page).toContain("80.0% remaining");
    expect(page).toContain("7.0% remaining");
    expect(page).toContain("95.0% remaining");
    expect(page).toContain("Claude · B");
    expect(page).toContain("Manage Claude sign-ins");
    expect(page).toContain('role="progressbar"');
    expect(page).toContain("Weekly quota unavailable");
    expect(page).toContain("Codex A/C serve sandboxes");
    expect(page).toContain("Refresh");
    expect(page).toContain("Check Quotas");
    expect(page).toContain("Run Refresher Now");
    expect(page).toContain("Every 30 minutes");
    expect(page).not.toContain("Turned off");
  });

  it("explains pause next to an accessible toggle and shows the separate setting audit", () => {
    context.error = null;
    context.state = { enabled: false, active_run: null, last_run: null, history: [], profiles: [],
      history_page: 1, history_page_size: 20, history_total: 0,
      settings_history: [{ changed_at: "2026-11-30T01:00:00Z", enabled: false }] };
    const page = renderToStaticMarkup(createElement(QuotasPage));
    expect(page).toContain('role="switch"');
    expect(page).toContain('aria-label="Automatic Refresher" aria-checked="false"');
    expect(page.indexOf('aria-label="Automatic Refresher"')).toBeLessThan(page.indexOf('Turned off'));
    expect(page).toContain('>Off</span>');
    expect(page).toContain("Turned off");
    expect(page).not.toContain("Every 30 minutes");
    expect(page).toContain("scheduled pings are disabled");
    expect(page).toContain("Manual runs still work");
    expect(page).toContain("Automatic refresher changes");
    expect(page).toContain('dateTime="2026-11-30T01:00:00Z"');
    expect(page).toContain("Paused scheduled pings");
  });

  it("shows pending resets without guessing a countdown and paginates run cards", () => {
    context.error = null;
    const profile = { provider: "claude" as const, profile: "B", checked_at: "2026-11-30T01:43:58Z",
      quota: { five_hour: { remaining_pct: 100, reset_at: null }, weekly: { remaining_pct: 94, reset_at: null } },
      last_ping_at: "2026-11-30T01:43:58Z", reset_pending: true, action: "pinged", error: null };
    context.state = { enabled: true, active_run: null, last_run: null, profiles: [profile],
      history_page: 2, history_page_size: 20, history_total: 46, settings_history: [], history: [
        { id: "run", source: "manual", started_at: "2026-11-30T01:43:58Z", finished_at: null,
          status: "ok", profiles: [profile], error: null },
        { id: "skipped", source: "cron", started_at: "2026-11-30T01:00:00Z", finished_at: null,
          status: "skipped_paused", profiles: [], error: null },
      ] };
    const page = renderToStaticMarkup(createElement(QuotasPage));
    expect(page).toContain("Ping sent; reset pending");
    expect(page).not.toContain("Resets in");
    expect(page).toContain("Skipped: automatic refresher paused");
    expect(page).toContain('<article');
    expect(page).not.toContain('<details');
    expect(page).toContain("Showing 21–40 of 46 runs · Page 2 of 3");
    expect(page).toContain('aria-label="Recent runs pagination"');
  });
});
