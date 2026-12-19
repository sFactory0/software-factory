import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DockerUsage } from "@dashboard/types";
import { DockerUsageCard } from "@/components/docker-usage-card";
import { DOCKER_USAGE_PATH } from "@/lib/docker-usage";

const hooks = vi.hoisted(() => ({
  state: undefined as unknown,
  initialized: false,
  effect: null as null | (() => void | (() => void)),
  effectDeps: undefined as unknown[] | undefined,
  cleanup: null as null | (() => void),
  unsubscribe: null as null | (() => void),
}));

vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return {
    ...actual,
    useState: <T,>(initial: T | (() => T)): [T, (value: T) => void] => {
      if (!hooks.initialized) {
        hooks.state = typeof initial === "function" ? (initial as () => T)() : initial;
        hooks.initialized = true;
      }
      return [hooks.state as T, (value: T) => { hooks.state = value; }];
    },
    useEffect: (effect: () => void | (() => void), deps?: unknown[]) => {
      const previous = hooks.effectDeps;
      const unchanged = Boolean(
        previous && deps && previous.length === deps.length &&
        previous.every((value, index) => Object.is(value, deps[index])),
      );
      if (!hooks.effect || !unchanged) {
        hooks.effect = effect;
        hooks.effectDeps = deps;
      }
    },
    useSyncExternalStore: <T,>(
      subscribe: (onStoreChange: () => void) => () => void,
      getSnapshot: () => T,
    ): T => {
      if (!hooks.unsubscribe) hooks.unsubscribe = subscribe(() => {});
      return getSnapshot();
    },
  };
});

type CardElement = ReactElement<{
  usage: DockerUsage | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}>;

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
      ],
    },
    refreshed_at: "2026-12-18T10:00:00+00:00",
    attempted_at: "2026-12-18T10:00:00+00:00",
    error: null,
    ...overrides,
  };
}

function callCard(): CardElement {
  return DockerUsageCard() as CardElement;
}

function mountCard(): CardElement {
  const element = callCard();
  if (!hooks.effect) throw new Error("DockerUsageCard did not register a mount effect.");
  hooks.cleanup = (hooks.effect() as (() => void) | undefined) ?? null;
  return element;
}

function cleanupCard() {
  hooks.cleanup?.();
  hooks.cleanup = null;
  hooks.unsubscribe?.();
  hooks.unsubscribe = null;
}

async function settle() {
  for (let index = 0; index < 5; index += 1) {
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
}

beforeEach(() => {
  hooks.state = undefined;
  hooks.initialized = false;
  hooks.effect = null;
  hooks.effectDeps = undefined;
  hooks.cleanup = null;
  hooks.unsubscribe = null;
});

afterEach(() => {
  cleanupCard();
  vi.unstubAllGlobals();
});

describe("DockerUsageCard production wiring", () => {
  it("mounts with the saved GET, refreshes through its button callback, and cleans up", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json(usage()))
      .mockResolvedValueOnce(Response.json(usage({ data: { ...usage().data!, recorded_usage: 20 } })));
    vi.stubGlobal("fetch", fetcher);

    mountCard();
    expect(fetcher.mock.calls[0][0]).toBe(DOCKER_USAGE_PATH);
    expect(fetcher.mock.calls[0][1]?.cache).toBe("no-store");
    const signal = fetcher.mock.calls[0][1]?.signal as AbortSignal;
    expect(signal.aborted).toBe(false);
    await settle();

    const loaded = callCard();
    expect(renderToStaticMarkup(loaded)).toContain("$15.16");
    expect(renderToStaticMarkup(loaded)).toContain("octocat");

    loaded.props.onRefresh();
    expect(fetcher.mock.calls[1][0]).toBe(`${DOCKER_USAGE_PATH}/refresh`);
    expect(fetcher.mock.calls[1][1]).toEqual({ cache: "no-store", method: "POST" });
    await settle();
    expect(renderToStaticMarkup(callCard())).toContain("$20.00");

    cleanupCard();
    expect(signal.aborted).toBe(true);
  });

  it("aborts the saved GET and discards its late result when the card cleans up", async () => {
    let resolve!: (response: Response) => void;
    const fetcher = vi.fn<typeof fetch>().mockImplementationOnce(
      (_input, _init) => new Promise<Response>((done) => { resolve = done; }),
    );
    vi.stubGlobal("fetch", fetcher);

    mountCard();
    const signal = fetcher.mock.calls[0][1]?.signal as AbortSignal;
    expect(signal.aborted).toBe(false);

    cleanupCard();
    expect(signal.aborted).toBe(true);
    resolve(Response.json(usage()));
    await settle();

    const after = callCard();
    expect(after.props.usage).toBeNull();
    expect(after.props.loading).toBe(true);
  });
});
