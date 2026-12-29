import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { noStorage } from "@/lib/dashboard/browser";
import type { ConfirmOptions } from "@/lib/dashboard/feedback";
import { createInventory, type Inventory, type InventoryState } from "@/lib/dashboard/inventory";
import type { FactoryCommitStatusView } from "@dashboard/types";
import { createModalProfile } from "@/lib/dashboard/modal-profile";
import { createRoute } from "@/lib/dashboard/route";
import { deferred } from "./support/render";

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response> | undefined;

/** A fake backend: handlers are tried in order; the first to return a response wins. */
function backend(...handlers: Handler[]) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? "GET" });
    for (const handler of handlers) {
      const reply = handler(url, init);
      if (reply) return reply;
    }
    return Response.json([]);
  }));
  const matching = (prefix: string) => calls.filter((c) => c.url.startsWith(prefix));
  return { calls, matching };
}

function setup({ path = "/", profile = "all", initial = {} as Partial<InventoryState> } = {}) {
  const route = createRoute(path);
  const modalProfile = createModalProfile({ storage: noStorage }, { selected: profile });
  const notify = vi.fn();
  const confirm = vi.fn<(options: ConfirmOptions) => Promise<boolean>>(async () => true);
  const tab = { navigate: vi.fn(), close: vi.fn() };
  const openTab = vi.fn<() => typeof tab | null>(() => tab);
  const inventory = createInventory({ profile: modalProfile, route, notify, confirm, openTab }, initial);
  const stop = inventory.start();
  return { route, modalProfile, notify, confirm, openTab, tab, inventory, stop };
}

/** Every distinct value a slice has had, so a test can prove stale data never showed up. */
function watch<K extends keyof InventoryState>(inventory: Inventory, key: K) {
  const seen: InventoryState[K][] = [];
  inventory.subscribe(() => seen.push(inventory.snapshot()[key]));
  return seen;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe.each([
  ["apps", "/api/apps?", false],
  ["sandboxes", "/api/sandboxes?", true],
  ["snapshots", "/api/snapshots?", true],
] as const)("%s refresh and the Modal Profile switch", (slice, prefix, switchRefreshes) => {
  it.each(["response", "body"] as const)("ignores a previous profile's late %s", async (phase) => {
    const oldData = [{ id: "previous-profile" }];
    const newData = [{ id: "current-profile" }];
    const response = deferred<Response>();
    const body = deferred<unknown>();
    const readingBody = deferred<boolean>();
    const oldResponse = {
      ok: true,
      json: () => {
        readingBody.resolve(true);
        return body.promise;
      },
    } as Response;
    backend((url) => {
      if (url.startsWith(prefix) && url.includes("profile=all")) {
        return phase === "response" ? response.promise : oldResponse;
      }
      if (url.startsWith(prefix)) return Response.json(newData);
    });
    const { inventory, modalProfile, stop } = setup();
    const seen = watch(inventory, slice);

    const pending = inventory.refresh(slice);
    if (phase === "body") await readingBody.promise;

    modalProfile.select("current");
    response.resolve(oldResponse);
    body.resolve(oldData);
    await pending;

    // A profile switch reloads sandboxes and snapshots only: nothing fetches apps any more (ADR 0239).
    if (switchRefreshes) {
      await vi.waitFor(() => expect(inventory.snapshot()[slice]).toEqual(newData));
    } else {
      expect(inventory.snapshot()[slice]).toEqual([]);
    }
    expect(seen).not.toContainEqual(oldData);
    stop();
  });
});

describe("per-list refresh", () => {
  it("runs one refresh per list at a time and reports its refreshing flag", async () => {
    const reply = deferred<Response>();
    const net = backend((url) => (url.startsWith("/api/snapshots") ? reply.promise : undefined));
    const { inventory } = setup();
    const first = inventory.refresh("snapshots");
    expect(inventory.snapshot().snapshotsRefreshing).toBe(true);
    await inventory.refresh("snapshots");
    expect(net.matching("/api/snapshots")).toHaveLength(1);

    reply.resolve(Response.json([{ image_id: "img-1" }]));
    await first;
    expect(inventory.snapshot()).toMatchObject({ snapshotsRefreshing: false, snapshots: [{ image_id: "img-1" }] });
  });

  it("keeps a list as it was when its request fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    backend(() => new Response("down", { status: 502 }));
    const { inventory } = setup({ initial: { apps: [{ app_id: "kept" } as never] } });
    await inventory.refresh("apps");
    expect(inventory.snapshot().apps).toEqual([{ app_id: "kept" }]);
    expect(inventory.snapshot().appsRefreshing).toBe(false);
  });

  it("asks for the selected profile on every list, and all_apps on sandboxes", async () => {
    const net = backend();
    const { inventory } = setup({ profile: "alpha beta" });
    await Promise.all([
      inventory.refresh("apps"),
      inventory.refresh("sandboxes"),
      inventory.refresh("snapshots"),
    ]);
    const urls = net.calls.map((c) => c.url);
    expect(urls).toContain("/api/apps?profile=alpha%20beta");
    expect(urls.some((url) => url.startsWith("/api/primes"))).toBe(false);
    expect(urls).toContain("/api/sandboxes?all_apps=true&profile=alpha%20beta");
    expect(urls).toContain("/api/snapshots?profile=alpha%20beta");
  });
});

describe("sandbox listing and the profile status", () => {
  it("asks for the per-profile status only on the All Profiles listing", async () => {
    const all = backend();
    const allView = setup({ profile: "all" });
    await allView.inventory.refresh("sandboxes");
    allView.stop();
    expect(all.calls.map((c) => c.url)).toEqual([
      "/api/sandboxes?all_apps=true&profile=all&include_profile_status=true",
    ]);

    const named = backend();
    const namedView = setup({ profile: "alpha" });
    await namedView.inventory.refresh("sandboxes");
    namedView.stop();
    expect(named.calls.map((c) => c.url)).toEqual(["/api/sandboxes?all_apps=true&profile=alpha"]);
  });

  it.each([
    ["the bare row list", [{ id: "sb-1" }], []],
    [
      "the status object, with its rows",
      { sandboxes: [{ id: "sb-1" }], profiles: [{ profile: "alpha", status: "error", error: "down", rows: 0 }] },
      [{ profile: "alpha", status: "error", error: "down", rows: 0 }],
    ],
  ])("shows the rows of %s and records each profile's status", async (_label, body, statuses) => {
    backend((url) => (url.startsWith("/api/sandboxes?") ? Response.json(body) : undefined));
    const { inventory, stop } = setup({ profile: "all" });
    await inventory.refresh("sandboxes");
    stop();
    expect(inventory.snapshot().sandboxes).toEqual([{ id: "sb-1" }]);
    expect(inventory.snapshot().sandboxProfiles).toEqual(statuses);
  });

  it("keeps the list as it was when the status object carries no row list", async () => {
    backend((url) => (url.startsWith("/api/sandboxes?") ? Response.json({ profiles: [] }) : undefined));
    const { inventory, stop } = setup({ profile: "all", initial: { sandboxes: [{ id: "kept" } as never] } });
    await inventory.refresh("sandboxes");
    stop();
    expect(inventory.snapshot().sandboxes).toEqual([{ id: "kept" }]);
  });
});

describe("reload", () => {
  it("shows loading until every list lands on a route that waits for all of them", async () => {
    const sandboxes = deferred<Response>();
    backend((url) => (url.startsWith("/api/sandboxes?") ? sandboxes.promise : undefined));
    const { inventory } = setup({ path: "/" });
    const done = inventory.reload();
    expect(inventory.snapshot().loading).toBe(true);
    await Promise.resolve();
    sandboxes.resolve(Response.json([{ id: "sb-1" }]));
    await done;
    expect(inventory.snapshot()).toMatchObject({ loading: false, sandboxes: [{ id: "sb-1" }] });
  });

  it("waits only for sandboxes on /sandboxes and only for snapshots on /snapshots", async () => {
    const slowSnapshots = deferred<Response>();
    backend((url) => (url.startsWith("/api/snapshots") ? slowSnapshots.promise : undefined));
    const sandboxesRoute = setup({ path: "/sandboxes" });
    await sandboxesRoute.inventory.reload();
    expect(sandboxesRoute.inventory.snapshot().loading).toBe(false);
    slowSnapshots.resolve(Response.json([]));

    const slowSandboxes = deferred<Response>();
    backend((url) => (url.startsWith("/api/sandboxes?") ? slowSandboxes.promise : undefined));
    const snapshotsRoute = setup({ path: "/snapshots" });
    await snapshotsRoute.inventory.reload();
    expect(snapshotsRoute.inventory.snapshot().loading).toBe(false);
    slowSandboxes.resolve(Response.json([]));
  });

  it("fetches only the Sandboxes and Snapshots lists, never Builder Workspaces (ADR 0239)", async () => {
    const net = backend();
    const { inventory, stop } = setup({ path: "/sandboxes" });
    await inventory.reload();
    stop();
    expect(net.matching("/api/apps")).toHaveLength(0);
    expect(net.matching("/api/sandboxes?")).toHaveLength(1);
    expect(net.matching("/api/snapshots?")).toHaveLength(1);
  });

  it("skips a silent reload while another is running but never a full one", async () => {
    const gate = deferred<Response>();
    const net = backend((url) => (url.startsWith("/api/snapshots") ? gate.promise : undefined));
    const { inventory } = setup({ path: "/snapshots" });
    const first = inventory.reloadSilently();
    await inventory.reloadSilently();
    expect(net.matching("/api/snapshots")).toHaveLength(1);
    const full = inventory.reload();
    expect(net.matching("/api/snapshots")).toHaveLength(2);
    gate.resolve(Response.json([]));
    await Promise.all([first, full]);
    await inventory.reloadSilently();
    expect(net.matching("/api/snapshots")).toHaveLength(3);
  });

  it("reloads for the newly selected profile, with costs, and drops what the old profile still had in flight", async () => {
    const oldSandboxes = deferred<Response>();
    const net = backend(
      (url) => (url.includes("/api/sandboxes?") && url.includes("profile=all") ? oldSandboxes.promise : undefined),
      (url) => (url.startsWith("/api/sandboxes?") ? Response.json([{ id: "new" }]) : undefined),
    );
    const { inventory, modalProfile } = setup({ path: "/sandboxes" });
    const first = inventory.reload();
    modalProfile.select("alpha");
    oldSandboxes.resolve(Response.json([{ id: "old" }]));
    await first;
    await vi.waitFor(() => expect(inventory.snapshot().sandboxes).toEqual([{ id: "new" }]));
    expect(net.calls.map((c) => c.url)).toContain("/api/sandboxes/costs?all_apps=true&profile=alpha");
  });
});

describe("costs", () => {
  it("refreshing Builder Workspaces also fetches costs, unforced", async () => {
    const net = backend();
    const { inventory } = setup();
    await inventory.refresh("apps");
    await inventory.refresh("sandboxes");
    expect(net.matching("/api/sandboxes/costs").map((c) => c.url)).toEqual([
      "/api/sandboxes/costs?all_apps=true&profile=all",
    ]);
  });

  it("forces a refresh on request and records when the costs were fetched", async () => {
    const net = backend((url) =>
      url.startsWith("/api/sandboxes/costs")
        ? Response.json({ costs: { "sb-1": { total_usd: 1 } }, fetched_at: "2026-11-30T10:00:00Z" })
        : undefined,
    );
    const { inventory } = setup();
    await inventory.refreshCosts();
    expect(net.calls[0].url).toBe("/api/sandboxes/costs?all_apps=true&profile=all&refresh=true");
    expect(inventory.snapshot()).toMatchObject({ costsLoading: false, costsFetchedAt: "2026-11-30T10:00:00Z" });
    expect(Object.keys(inventory.snapshot().sandboxCosts)).toEqual(["sb-1"]);
  });

  it("applies only the latest cost answer", async () => {
    const first = deferred<Response>();
    let call = 0;
    backend((url) => {
      if (!url.startsWith("/api/sandboxes/costs")) return undefined;
      return ++call === 1 ? first.promise : Response.json({ costs: { newer: {} }, fetched_at: "t2" });
    });
    const { inventory } = setup();
    const older = inventory.refreshCosts();
    await inventory.refreshCosts();
    first.resolve(Response.json({ costs: { older: {} }, fetched_at: "t1" }));
    await older;
    expect(Object.keys(inventory.snapshot().sandboxCosts)).toEqual(["newer"]);
    expect(inventory.snapshot().costsLoading).toBe(false);
  });

  it("fetches costs on a full reload, but on a silent one only once the 60 s throttle has elapsed", async () => {
    vi.useFakeTimers();
    const net = backend();
    const { inventory } = setup({ path: "/sandboxes" });
    await inventory.reload();
    expect(net.matching("/api/sandboxes/costs")).toHaveLength(1);
    await inventory.reloadSilently();
    expect(net.matching("/api/sandboxes/costs")).toHaveLength(1);
    vi.setSystemTime(Date.now() + 60_000);
    await inventory.reloadSilently();
    expect(net.matching("/api/sandboxes/costs")).toHaveLength(2);
  });
});

describe("auto-refresh", () => {
  beforeEach(() => vi.useFakeTimers());

  it("refreshes the lists of the current route every 5 s, only while switched on", async () => {
    const net = backend();
    const { inventory, route } = setup({ path: "/" });
    await vi.advanceTimersByTimeAsync(20_000);
    expect(net.calls).toHaveLength(0);

    inventory.setAutoRefresh(true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(net.calls).toHaveLength(0); // the landing route redirects to Sandboxes, so it polls nothing (ADR 0239)

    route.set("/sandboxes");
    await vi.advanceTimersByTimeAsync(5000);
    expect(net.matching("/api/apps")).toHaveLength(0);
    expect(net.matching("/api/sandboxes?")).toHaveLength(1);
    expect(net.matching("/api/primes")).toHaveLength(0);

    route.set("/snapshots");
    await vi.advanceTimersByTimeAsync(5000);
    expect(net.matching("/api/snapshots")).toHaveLength(1);

    route.set("/settings");
    const before = net.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(net.calls).toHaveLength(before);

    inventory.setAutoRefresh(false);
    route.set("/snapshots");
    await vi.advanceTimersByTimeAsync(10_000);
    expect(net.matching("/api/snapshots")).toHaveLength(1);
  });

  it("on /sandboxes refreshes sandboxes every tick but costs only each 60 s", async () => {
    const net = backend();
    const { inventory } = setup({ path: "/sandboxes" });
    inventory.setAutoRefresh(true);
    await vi.advanceTimersByTimeAsync(55_000);
    expect(net.matching("/api/sandboxes?")).toHaveLength(11);
    expect(net.matching("/api/sandboxes/costs")).toHaveLength(1); // the first tick finds them due
    await vi.advanceTimersByTimeAsync(60_000);
    expect(net.matching("/api/sandboxes/costs")).toHaveLength(2);
    expect(net.matching("/api/sandbox-commits")).toHaveLength(0);
  });

  it("does not stack requests: a slow list is not asked again until it answers", async () => {
    const slow = deferred<Response>();
    const net = backend((url) => (url.startsWith("/api/snapshots") ? slow.promise : undefined));
    const { inventory } = setup({ path: "/snapshots" });
    inventory.setAutoRefresh(true);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(net.matching("/api/snapshots")).toHaveLength(1);
    slow.resolve(Response.json([]));
    await vi.advanceTimersByTimeAsync(5000);
    expect(net.matching("/api/snapshots")).toHaveLength(2);
  });

  it("stops polling when the module is stopped", async () => {
    const net = backend();
    const { inventory, stop } = setup({ path: "/snapshots" });
    inventory.setAutoRefresh(true);
    stop();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(net.calls).toHaveLength(0);
  });
});

describe("changing what exists", () => {
  const sandbox = { id: "sb-1", name: "Alpha", running: true, profile: "alpha" } as never;

  it("terminates a sandbox after confirming: posts with its profile, drops its cost, toasts and reloads", async () => {
    const net = backend();
    const { inventory, notify, confirm } = setup({
      initial: { sandboxCosts: { "sb-1": {} as never, "sb-2": {} as never } },
    });
    await inventory.terminateSandbox(sandbox);
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ title: "Terminate Sandbox", destructive: true }));
    expect(net.calls.find((c) => c.method === "POST")?.url).toBe("/api/sandboxes/sb-1/terminate?profile=alpha");
    expect(notify).toHaveBeenCalledWith("Sandbox sb-1 terminated.");
    expect(Object.keys(inventory.snapshot().sandboxCosts)).not.toContain("sb-1");
    expect(net.matching("/api/sandboxes?").length).toBeGreaterThan(0);
  });

  it("does nothing when the operator declines", async () => {
    const net = backend();
    const { inventory, confirm } = setup();
    confirm.mockResolvedValueOnce(false);
    await inventory.terminateSandbox(sandbox);
    expect(net.calls).toHaveLength(0);
  });

  it("reports a failed termination and does not reload", async () => {
    const net = backend((_url, init) =>
      init?.method === "POST" ? Response.json({ detail: "Modal refused" }, { status: 500 }) : undefined,
    );
    const { inventory, notify } = setup();
    await inventory.terminateSandbox(sandbox);
    expect(notify).toHaveBeenCalledWith("Error terminating sandbox: Modal refused", "error");
    expect(net.calls.filter((c) => c.method === "GET")).toHaveLength(0);
  });

  it("removes a snapshot record and reloads", async () => {
    const net = backend();
    const { inventory, notify } = setup({ path: "/snapshots" });
    await inventory.deleteSnapshotRecord({ image_id: "img-9" } as never);
    expect(net.calls.find((c) => c.method === "DELETE")?.url).toBe("/api/snapshots/img-9");
    expect(notify).toHaveBeenCalledWith("Snapshot record removed.");
    expect(net.matching("/api/snapshots").length).toBeGreaterThan(1);
  });

  it("opens a Builder Workspace in a new tab, minting its pairing token only then", async () => {
    const net = backend((url) => (url.endsWith("/open") ? Response.json({ handoff_url: "https://t3.example/handoff" }) : undefined));
    const { inventory, openTab, tab } = setup();
    expect(net.matching("/api/apps/app-1/open")).toHaveLength(0);
    const opening = inventory.openFactoryApp({ app_id: "app-1" });
    expect(openTab).toHaveBeenCalledTimes(1);
    expect(net.matching("/api/apps/app-1/open")).toHaveLength(1);
    await opening;
    expect(tab.navigate).toHaveBeenCalledWith("https://t3.example/handoff");
    expect(tab.close).not.toHaveBeenCalled();
  });

  it("opens the tab inside the click, before waiting on the pairing token", async () => {
    const order: string[] = [];
    backend((url) => {
      if (url.endsWith("/open")) order.push("token requested");
      return url.endsWith("/open") ? Response.json({ handoff_url: "https://t3.example/handoff" }) : undefined;
    });
    const { inventory, openTab } = setup();
    openTab.mockImplementation(() => {
      order.push("tab opened");
      return { navigate: vi.fn(), close: vi.fn() };
    });
    await inventory.openFactoryApp({ app_id: "app-1" });
    expect(order).toEqual(["tab opened", "token requested"]);
  });

  it("asks for pop-ups to be allowed, and mints no token, when the browser blocks the tab", async () => {
    const net = backend();
    const { inventory, openTab, notify } = setup();
    openTab.mockReturnValue(null);
    await inventory.openFactoryApp({ app_id: "app-1" });
    expect(net.matching("/api/apps/app-1/open")).toHaveLength(0);
    expect(notify).toHaveBeenCalledWith(expect.stringContaining("blocked the new tab"), "error");
  });

  it("tells the operator a stopped sandbox needs relaunching, closes the tab, and refreshes quietly", async () => {
    const net = backend((url) =>
      url.endsWith("/open") ? Response.json({ detail: { code: "sandbox_stopped", message: "stopped" } }, { status: 409 }) : undefined,
    );
    const { inventory, tab, notify } = setup({ path: "/snapshots" });
    await inventory.openFactoryApp({ app_id: "app-1" });
    expect(tab.navigate).not.toHaveBeenCalled();
    expect(tab.close).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith("Sandbox stopped — use Relaunch or Resume Snapshot.", "error");
    expect(net.matching("/api/snapshots").length).toBeGreaterThan(0);
  });

  it("reports any other open failure and closes the tab", async () => {
    backend((url) => (url.endsWith("/open") ? Response.json({ detail: "T3 is down" }, { status: 500 }) : undefined));
    const { inventory, notify, tab } = setup();
    await inventory.openFactoryApp({ app_id: "app-1" });
    expect(tab.navigate).not.toHaveBeenCalled();
    expect(tab.close).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith("Could not open T3 chat: T3 is down", "error");
  });

  it("records a generated pairing URL on exactly one sandbox", () => {
    const { inventory } = setup({
      initial: { sandboxes: [{ id: "sb-1", running: true }, { id: "sb-2", running: true }] as never },
    });
    inventory.recordPairUrl("sb-2", "https://pair.example/x");
    expect(inventory.snapshot().sandboxes).toEqual([
      { id: "sb-1", running: true },
      { id: "sb-2", running: true, t3_pair_url: "https://pair.example/x" },
    ]);
  });
});

const commitView = (section: "sandboxes" | "snapshots", patch: Partial<FactoryCommitStatusView> = {}): FactoryCommitStatusView => ({
  section,
  configured: true,
  available: true,
  repository: "acme/software-factory",
  checked_at: "2026-12-16T10:00:00Z",
  attempted_at: "2026-12-16T10:00:00Z",
  error: null,
  main: { sha: "1".repeat(40), short: "1111111", message: "newest", committed_at: "2026-12-16T09:00:00Z", url: "https://github.com/acme/software-factory/commit/1111111" },
  revisions: {
    ["2".repeat(40)]: {
      state: "behind", behind_main: 5, ahead_of_main: 0,
      commit: { sha: "2".repeat(40), short: "2222222", message: "older", committed_at: "2026-12-15T09:00:00Z", url: "https://github.com/acme/software-factory/commit/2222222" },
      error: null,
    },
  },
  ...patch,
});

describe("Factory commit status", () => {
  it("loads saved status for both sections without refreshing", async () => {
    const saved = {
      sandboxes: commitView("sandboxes"),
      snapshots: commitView("snapshots", { checked_at: null, revisions: {} }),
    };
    const net = backend((url) => (url === "/api/sandbox-commits" ? Response.json(saved) : undefined));
    const { inventory } = setup({ path: "/sandboxes" });
    await inventory.loadFactoryCommitStatus();
    expect(net.calls).toEqual([{ url: "/api/sandbox-commits", method: "GET" }]);
    expect(inventory.snapshot().factoryCommitStatus.sandboxes.checked_at).toBe("2026-12-16T10:00:00Z");
    expect(inventory.snapshot().factoryCommitStatus.snapshots.revisions).toEqual({});
  });

  it("refreshes a section with distinct normalized running-sandbox commits and saves the answer", async () => {
    const bodies: unknown[] = [];
    const sha = "A".repeat(40);
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/sandbox-commits/refresh") {
        bodies.push(JSON.parse(String(init?.body)));
        const base = commitView("sandboxes");
        return Response.json({
          ...base,
          revisions: { [sha.toLowerCase()]: base.revisions?.["2".repeat(40)] },
        });
      }
      return Response.json([]);
    }));
    const { inventory } = setup({
      initial: {
        sandboxes: [
          { id: "sb-1", running: true, software_factory_commit: sha },
          { id: "sb-2", running: true, features: { software_factory_commit: sha.toLowerCase() } },
          { id: "sb-stopped", running: false, software_factory_commit: "B".repeat(40) },
          { id: "sb-unknown", running: true, software_factory_commit: "unknown" },
        ] as never,
      },
    });
    await inventory.refreshFactoryCommitStatus("sandboxes");
    expect(bodies).toEqual([{ section: "sandboxes", revisions: [sha.toLowerCase()] }]);
    expect(inventory.snapshot().factoryCommitStatus.sandboxes.revisions[sha.toLowerCase()].behind_main).toBe(5);
    expect(inventory.snapshot().factoryCommitRefreshing.sandboxes).toBe(false);
  });

  it("retains saved counts and last-checked time when a refresh request fails", async () => {
    const kept = commitView("sandboxes");
    backend((_url, init) => (
      init?.method === "POST" ? Response.json({ detail: "GitHub refused the request" }, { status: 502 }) : undefined
    ));
    const { inventory } = setup({
      initial: { factoryCommitStatus: { sandboxes: kept } as never },
    });
    await inventory.refreshFactoryCommitStatus("sandboxes");
    const status = inventory.snapshot().factoryCommitStatus.sandboxes;
    expect(status.revisions).toEqual(kept.revisions);
    expect(status.checked_at).toBe("2026-12-16T10:00:00Z");
    expect(status.error).toBe("GitHub refused the request");
    expect(inventory.snapshot().factoryCommitRefreshing.sandboxes).toBe(false);
  });
});
