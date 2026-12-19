import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockerUsage } from "@dashboard/types";
import { DockerUsageView } from "@/components/docker-usage-card";
import {
  DOCKER_USAGE_PATH,
  DockerUsageController,
  loadDockerUsage,
  refreshDockerUsage,
} from "@/lib/docker-usage";

afterEach(() => vi.unstubAllGlobals());

type Element = ReactElement<Record<string, unknown>>;

function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

function labelOf(node: unknown): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(labelOf).join("");
  if (isValidElement<{ children?: unknown }>(node)) return labelOf(node.props.children);
  return "";
}

function click(tree: ReactElement, label: string) {
  const button = findAll(
    tree,
    (element) => element.type === "button" && labelOf(element.props.children).includes(label),
  )[0];
  if (!button) throw new Error(`No ${label} button in the Docker Cloud usage card.`);
  (button.props.onClick as () => void)();
}

function panel(
  controller: DockerUsageController,
  onRefresh: () => void = () => void controller.refresh(),
): ReactElement {
  const state = controller.getSnapshot();
  return DockerUsageView({
    usage: state.usage,
    loading: state.loading,
    error: state.error,
    onRefresh,
  }) as ReactElement;
}

function renderController(controller: DockerUsageController): string {
  return renderToStaticMarkup(panel(controller));
}

function usage(overrides: Partial<DockerUsage> = {}): DockerUsage {
  return {
    connected: true,
    account_name: "octocat",
    available: true,
    data: {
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

  it("shows the saved connection account in the not-yet-refreshed state and a failed refresh as an alert", () => {
    const empty = render(usage({ data: null, available: false, refreshed_at: null, attempted_at: null, error: null }));
    expect(empty).toContain("octocat");
    expect(empty).toContain("Docker account");
    expect(empty).toContain("No Docker Cloud usage has been refreshed yet. Click Refresh usage.");

    const failed = render(usage({ data: null, available: false, error: "Docker Cloud billing is temporarily unavailable. Try Refresh." }));
    expect(failed).toContain("octocat");
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("temporarily unavailable");
    expect(failed).not.toContain("$0.00");
  });

  it("shows missing figures as unavailable rather than zero", () => {
    const html = render(usage({
      data: {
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

  it("shows malformed billing dates as unavailable instead of crashing", () => {
    const html = render(usage({
      refreshed_at: "not-a-date",
      data: {
        ...usage().data!,
        period_start: "not-a-date",
        period_end: "2026-13-40T00:00:00Z",
      },
    }));

    expect(html).toContain("Billing cycle unavailable · Usage recorded so far");
    expect(html).toContain("Last updated unavailable");
    expect(html).toContain("$15.16");
    expect(html).not.toContain("Invalid time value");
  });

  it("shows every reported credit balance instead of dropping entries silently", () => {
    const credit_balances = Array.from({ length: 25 }, (_, index) => ({
      balance_key: `balance-${index}`,
      name: `Balance ${index}`,
      remaining: index,
      currency: "USD",
    }));
    const html = render(usage({ data: { ...usage().data!, credit_balances } }));

    expect(html.match(/<li/g)).toHaveLength(25);
    expect(html).toContain("Balance 0");
    expect(html).toContain("Balance 24");
    expect(html).toContain("$24.00");
  });

  it("does not substitute the bill currency or USD for a balance with missing currency", () => {
    for (const currency of [null, "", "  "]) {
      const html = render(usage({
        data: {
          ...usage().data!,
          currency: "USD",
          credit_balances: [
            { balance_key: "compute", name: "Compute credit", remaining: 12.5, currency },
            { balance_key: "promo", name: "Promo credit", remaining: 3, currency: "EUR" },
          ],
        },
      }));

      expect(html).toContain("Compute credit");
      expect(html).not.toContain("$12.50");
      expect(html).not.toContain("12.50 USD");
      expect(html).toContain("3.00 EUR");
      expect(html.match(/>Unavailable</g)?.length).toBe(1);
    }

    const single = render(usage({
      data: {
        ...usage().data!,
        currency: "USD",
        credit_balances: [{ balance_key: "compute", name: "Compute credit", remaining: 12.5, currency: null }],
      },
    }));
    expect(single).not.toContain("$12.50");
    expect(single).toContain(">Unavailable<");
  });

  it("keeps the account caption when the connection account is literally Docker account", () => {
    const html = render(usage({ account_name: "Docker account" }));

    expect(html.match(/Docker account/g)?.length).toBeGreaterThanOrEqual(2);
  });
});

describe("Docker Cloud usage card lifecycle", () => {
  it("loads the saved snapshot on mount and posts an explicit refresh from the button", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json(usage()))
      .mockResolvedValueOnce(Response.json(usage({ data: { ...usage().data!, recorded_usage: 20 } })));
    vi.stubGlobal("fetch", fetcher);
    const controller = new DockerUsageController();

    const mounted = controller.mount();
    expect(controller.getSnapshot().loading).toBe(true);
    await mounted;

    expect(fetcher.mock.calls[0][0]).toBe(DOCKER_USAGE_PATH);
    expect(fetcher.mock.calls[0][1]?.cache).toBe("no-store");
    const signal = fetcher.mock.calls[0][1]?.signal as AbortSignal;
    expect(signal?.aborted).toBe(false);
    expect(renderController(controller)).toContain("$15.16");

    let refresh: Promise<void> | undefined;
    click(panel(controller, () => { refresh = controller.refresh(); }), "Refresh usage");
    expect(controller.getSnapshot().loading).toBe(true);
    await refresh;

    expect(fetcher.mock.calls[1][0]).toBe(`${DOCKER_USAGE_PATH}/refresh`);
    expect(fetcher.mock.calls[1][1]).toEqual({ cache: "no-store", method: "POST" });
    const shown = renderController(controller);
    expect(shown).toContain("$20.00");
    expect(shown).not.toContain("Refreshing usage…");
    controller.dispose();
  });

  it("aborts the mount read on disposal and discards its late result", async () => {
    let resolve!: (response: Response) => void;
    const fetcher = vi.fn<typeof fetch>().mockImplementationOnce(
      (_input, _init) => new Promise<Response>((done) => { resolve = done; }),
    );
    vi.stubGlobal("fetch", fetcher);
    const controller = new DockerUsageController();

    const mounted = controller.mount();
    const signal = fetcher.mock.calls[0][1]?.signal as AbortSignal;
    expect(signal?.aborted).toBe(false);

    controller.dispose();
    expect(signal.aborted).toBe(true);

    resolve(Response.json(usage()));
    await mounted;
    expect(controller.getSnapshot().usage).toBeNull();
    expect(controller.getSnapshot().loading).toBe(true);
  });

  it("retains the last saved snapshot as stale when a refresh fails", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json(usage()))
      .mockRejectedValueOnce(new Error("Docker Cloud billing could not be reached. Try Refresh."));
    vi.stubGlobal("fetch", fetcher);
    const controller = new DockerUsageController();
    await controller.mount();

    let refresh: Promise<void> | undefined;
    click(panel(controller, () => { refresh = controller.refresh(); }), "Refresh usage");
    await refresh;

    expect(controller.getSnapshot().usage?.data?.recorded_usage).toBe(15.1647);
    expect(controller.getSnapshot().error).toBe("Docker Cloud billing could not be reached. Try Refresh.");
    expect(controller.getSnapshot().loading).toBe(false);
    const shown = renderController(controller);
    expect(shown).toContain("Stale · last successful values");
    expect(shown).toContain('role="alert"');
    expect(shown).toContain("could not be reached");
    expect(shown).toContain("$15.16");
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
