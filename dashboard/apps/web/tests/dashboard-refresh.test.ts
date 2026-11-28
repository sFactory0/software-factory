import { afterEach, describe, expect, it, vi } from "vitest";

const observed = vi.hoisted(() => ({ updates: [] as unknown[] }));

// Exercise the provider's actual callbacks without mounting its unrelated modals.
vi.mock("react", async (importOriginal) => ({
  ...await importOriginal<typeof import("react")>(),
  useState: (initial: unknown) => [
    typeof initial === "function" ? initial() : initial,
    (value: unknown) => { observed.updates.push(value); },
  ],
  useRef: (current: unknown) => ({ current }),
  useCallback: (callback: unknown) => callback,
  useMemo: (compute: () => unknown) => compute(),
  useEffect: () => {},
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/sandboxes",
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/hooks/use-launch-observer", () => ({
  useLaunchObserver: () => ({ track: vi.fn(), dismiss: vi.fn() }),
}));

import { DashboardProvider } from "@/components/dashboard-provider";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

afterEach(() => {
  vi.unstubAllGlobals();
  observed.updates.length = 0;
});

describe.each([
  ["refreshApps", "/api/apps?"],
  ["refreshPrimes", "/api/primes?"],
  ["refreshSandboxes", "/api/sandboxes?"],
  ["refreshSnapshots", "/api/snapshots?"],
] as const)("%s", (action, prefix) => {
  it.each(["response", "body"] as const)("ignores a previous profile's late %s", async (phase) => {
    const oldData = [{ id: "previous-profile" }];
    const newData = [{ id: "current-profile" }];
    const response = deferred<Response>();
    const body = deferred<unknown>();
    const readingBody = deferred<boolean>();
    const oldResponse = {
      ok: true,
      json: () => { readingBody.resolve(true); return body.promise; },
    } as Response;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url.startsWith(prefix) && url.includes("profile=all")) {
        return phase === "response" ? response.promise : oldResponse;
      }
      return Response.json(newData);
    }));
    const dashboard = DashboardProvider({ children: null }).props.value;
    const pending = dashboard[action]();
    if (phase === "body") await readingBody.promise;

    dashboard.selectProfile("current");
    response.resolve(oldResponse);
    body.resolve(oldData);
    await pending;

    await vi.waitFor(() => expect(observed.updates).toContainEqual(newData));
    expect(observed.updates).not.toContainEqual(oldData);
  });
});
