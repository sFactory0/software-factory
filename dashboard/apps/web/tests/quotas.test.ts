import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { QuotaState } from "@dashboard/types";

const context = vi.hoisted(() => ({ state: null as QuotaState | null, error: null as string | null,
  busy: false, refreshing: false, reload: vi.fn(), run: vi.fn(), setEnabled: vi.fn() }));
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
    context.state = { enabled: true, active_run: null, last_run: null, history: [], profiles: [
      { provider: "antigravity", profile: "custom", checked_at: "2026-11-27T15:00:00Z",
        quota: { five_hour: { remaining_pct: 80, reset_at: null }, weekly: { remaining_pct: 7, reset_at: null } },
        last_ping_at: null, action: "check_only", error: null },
      { provider: "codex", profile: "B", checked_at: null, quota: null,
        last_ping_at: null, action: "error", error: "Weekly quota unavailable" },
    ] };
    const page = renderToStaticMarkup(createElement(QuotasPage));
    expect(page).toContain("80.0% remaining");
    expect(page).toContain("7.0% remaining");
    expect(page).toContain('role="progressbar"');
    expect(page).toContain("Weekly quota unavailable");
    expect(page).toContain("Codex A/C serve sandboxes");
    expect(page).toContain("Refresh");
    expect(page).toContain("Check Quotas");
    expect(page).toContain("Run Refresher Now");
  });
});
