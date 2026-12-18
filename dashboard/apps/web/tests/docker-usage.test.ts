import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockerUsage } from "@dashboard/types";
import { DockerUsageView } from "@/components/docker-usage-card";
import {
  DOCKER_USAGE_PATH,
  loadDockerUsage,
  refreshDockerUsage,
} from "@/lib/docker-usage";

afterEach(() => vi.unstubAllGlobals());

function usage(overrides: Partial<DockerUsage> = {}): DockerUsage {
  return {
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
        { balance_key: "promo", name: "Promo credit", remaining: 3, currency: "EUR" },
      ],
    },
    refreshed_at: "2026-12-18T10:00:00+00:00",
    attempted_at: "2026-12-18T10:00:00+00:00",
    error: null,
    ...overrides,
  };
}

function render(usageValue: DockerUsage | null, error: string | null = null, loading = false): string {
  return renderToStaticMarkup(createElement(DockerUsageView, {
    usage: usageValue,
    loading,
    error,
    onRefresh() {},
  }));
}

describe("Docker Cloud usage card", () => {
  it("shows account-wide usage, credits, separate balances, billing cycle and the Docker billing link", () => {
    const html = render(usage());

    expect(html).toContain("Docker Cloud usage");
    expect(html).toContain("octocat");
    expect(html).toContain("Docker account");
    expect(html).toContain("Recorded usage");
    expect(html).toContain("$15.16");
    expect(html).toContain("Credits applied");
    expect(html).toContain("$1.25");
    expect(html).toContain("Available compute balance");
    expect(html).toContain("Compute credit");
    expect(html).toContain("$12.50");
    expect(html).toContain("Promo credit");
    expect(html).toContain("3.00 EUR");
    expect(html).not.toContain("15.50");
    expect(html).toContain("Dec 1, 2026 – Dec 31, 2026 · UTC");
    expect(html).toContain("Usage recorded so far");
    expect(html).toContain("Last updated");
    expect(html).toContain("https://sandboxes.docker.com/usage");
    expect(html).toContain("Verify in Docker billing");
    expect(html).toContain("Refresh usage");
    expect(html).toContain("whole Docker account");
    expect(html).toContain("may be delayed");
    expect(html).toContain("separate from inference credits");
  });

  it("renders nothing when Docker is disconnected or has not answered", () => {
    expect(render(null)).toBe("");
    expect(render({ ...usage(), connected: false, data: null, account_name: null })).toBe("");
    expect(render({ ...usage(), connected: true, data: null, available: false })).not.toContain("<article");
  });

  it("shows the not-yet-refreshed state and a failed refresh as an alert", () => {
    const empty = render(usage({ data: null, available: false, refreshed_at: null, attempted_at: null, error: null }));
    expect(empty).toContain("No Docker Cloud usage has been refreshed yet. Click Refresh usage.");

    const failed = render(usage({ data: null, available: false, error: "Docker Cloud billing is temporarily unavailable. Try Refresh." }));
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("temporarily unavailable");
    expect(failed).not.toContain("$0.00");
  });

  it("shows missing figures as unavailable rather than zero", () => {
    const html = render(usage({
      data: {
        account_name: "octocat",
        currency: "USD",
        recorded_usage: null,
        credits_applied: null,
        period_start: null,
        period_end: null,
        credit_balances: [],
      },
    }));

    expect(html.match(/Unavailable/g)?.length).toBeGreaterThanOrEqual(3);
    expect(html).toContain("Billing cycle unavailable");
    expect(html).not.toContain("$0.00");
  });

  it("marks retained figures stale when a refresh fails", () => {
    const html = render(usage(), "Docker Cloud billing could not be reached. Try Refresh.");
    expect(html).toContain("Stale · last successful values");
    expect(html).toContain('role="alert"');
    expect(html).toContain("could not be reached");
    expect(html).toContain("$15.16");
  });
});

describe("Docker Cloud usage client", () => {
  it("loads the saved snapshot and posts an explicit refresh with no caching", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json(usage()))
      .mockResolvedValueOnce(Response.json(usage({ data: null, available: false })));
    vi.stubGlobal("fetch", fetcher);
    const controller = new AbortController();

    expect((await loadDockerUsage(controller.signal)).data?.recorded_usage).toBe(15.1647);
    expect(fetcher).toHaveBeenNthCalledWith(1, DOCKER_USAGE_PATH, {
      cache: "no-store",
      signal: controller.signal,
    });

    expect((await refreshDockerUsage()).available).toBe(false);
    expect(fetcher).toHaveBeenNthCalledWith(2, `${DOCKER_USAGE_PATH}/refresh`, {
      cache: "no-store",
      method: "POST",
    });
  });

  it("reports API errors and rejects malformed usage payloads", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json({ detail: "Docker is not connected." }, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ connected: "yes" }));
    vi.stubGlobal("fetch", fetcher);

    await expect(refreshDockerUsage()).rejects.toThrow("Docker is not connected.");
    await expect(loadDockerUsage()).rejects.toThrow();
  });
});
