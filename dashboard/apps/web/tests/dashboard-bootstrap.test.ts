import { afterEach, describe, expect, it, vi } from "vitest";
import type { BrowserPort } from "@/lib/dashboard/browser";
import { MODAL_PROFILE_STORAGE_KEY } from "@/lib/dashboard/modal-profile";
import { createDashboard } from "@/lib/dashboard";
import { IssueEditor } from "@/lib/issue-editor";
import { deferred } from "./support/render";

function fakeBrowser(remembered: Record<string, string> = {}, pendingLaunch: string | null = null) {
  const data = new Map(Object.entries(remembered));
  const guards: (() => boolean)[] = [];
  const removed = vi.fn();
  const browser: BrowserPort = {
    storage: { get: (k) => data.get(k) ?? null, set: (k, v) => void data.set(k, v) },
    openTab: vi.fn(() => null),
    pendingLaunchId: () => pendingLaunch,
    setLaunchId: vi.fn(),
    guardUnload(shouldWarn) {
      guards.push(shouldWarn);
      return removed;
    },
  };
  return { browser, data, guards, removed };
}

const launchStatus = (status: string) => ({
  request: { request_id: "req-7", app_id: "a", kind: "create", status, current_label: status, steps: [], logs: [], created_at: "t", updated_at: "t" },
  app: null,
});

function backend(overrides: Record<string, () => Response | Promise<Response>> = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    const key = Object.keys(overrides).find((prefix) => url.startsWith(prefix));
    if (key) return overrides[key]();
    if (url === "/api/profiles") return Response.json([{ name: "alpha", active: true }, { name: "beta", active: false }]);
    if (url === "/api/models") return Response.json([]);
    if (url === "/api/host-config") return Response.json({ settings: [], credentials: [] });
    if (url === "/api/settings") return Response.json({ writing_model: "m", default_repository: "sFactory0/software-factory", org: "sFactory0", updated_at: null, options: [] });
    if (url === "/api/github/repos") return Response.json({ org: "sFactory0", refreshed_at: null, repos: [{ full_name: "sFactory0/software-factory", name: "software-factory", owner: "sFactory0", private: false, default_branch: "develop" }] });
    if (url === "/api/scratchpad/notes") return Response.json({ raw_directory: "raw", raw: [] });
    if (url.startsWith("/api/launches/")) return Response.json(launchStatus("failed"));
    return Response.json([]);
  }));
  return calls;
}

const inventoryCalls = (calls: string[]) =>
  calls.filter((u) => /^\/api\/(apps|sandboxes|snapshots)(\?|$)/.test(u) || u.startsWith("/api/sandboxes/costs"));

afterEach(() => vi.unstubAllGlobals());

describe("first load", () => {
  it("restores the remembered Modal Profile first, so every profile-scoped request uses it", async () => {
    const calls = backend();
    const { browser } = fakeBrowser({ [MODAL_PROFILE_STORAGE_KEY]: "beta" });
    const dashboard = createDashboard({ path: "/sandboxes", browser });
    const stop = dashboard.start();
    expect(dashboard.modalProfile.current()).toBe("beta");
    await vi.waitFor(() => expect(calls.some((u) => u.startsWith("/api/snapshots"))).toBe(true));
    for (const url of inventoryCalls(calls)) expect(url).toContain("profile=beta");
    stop();
  });

  it("finishes loading settings and the catalog before it starts the Builder on the Default Repository and loads Inventory", async () => {
    const settings = deferred<Response>();
    const calls = backend({ "/api/settings": () => settings.promise });
    const dashboard = createDashboard({ path: "/", browser: fakeBrowser().browser });
    const stop = dashboard.start();

    await vi.waitFor(() => expect(calls).toContain("/api/scratchpad/notes"));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(inventoryCalls(calls)).toEqual([]);
    expect(dashboard.builder.snapshot().draft.repo).toBeNull();

    settings.resolve(Response.json({ writing_model: "m", default_repository: "sFactory0/software-factory", org: "sFactory0", updated_at: null, options: [] }));
    await vi.waitFor(() => expect(inventoryCalls(calls).length).toBeGreaterThan(0));
    expect(dashboard.builder.snapshot().draft).toMatchObject({ repo: "sFactory0/software-factory", branch: "develop" });
    stop();
  });

  it("loads Host Configuration alongside, and a slow or failing answer never holds Inventory back", async () => {
    const hostConfig = deferred<Response>();
    const calls = backend({ "/api/host-config": () => hostConfig.promise });
    const dashboard = createDashboard({ path: "/", browser: fakeBrowser().browser });
    const stop = dashboard.start();

    await vi.waitFor(() => expect(inventoryCalls(calls).length).toBeGreaterThan(0));
    expect(calls.filter((u) => u === "/api/host-config")).toHaveLength(1);
    expect(dashboard.hostConfig.snapshot().status).toBe("idle");

    vi.spyOn(console, "error").mockImplementation(() => undefined);
    hostConfig.resolve(Response.json({ detail: "down" }, { status: 503 }));
    await vi.waitFor(() => expect(dashboard.hostConfig.snapshot().status).toBe("unavailable"));
    stop();
  });

  it("follows a Launch Request named in the URL only after Inventory has loaded", async () => {
    const sandboxes = deferred<Response>();
    const calls = backend({ "/api/sandboxes?": () => sandboxes.promise });
    const { browser } = fakeBrowser({}, "req-7");
    const dashboard = createDashboard({ path: "/sandboxes", browser });
    const stop = dashboard.start();

    await vi.waitFor(() => expect(calls.some((u) => u.startsWith("/api/sandboxes?"))).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(calls.some((u) => u.startsWith("/api/launches/"))).toBe(false);

    sandboxes.resolve(Response.json([]));
    await vi.waitFor(() => expect(calls).toContain("/api/launches/req-7"));
    expect(browser.setLaunchId).toHaveBeenCalledWith("req-7");
    stop();
  });

  it("loads once however many times it is started, as under React strict mode", async () => {
    const calls = backend();
    const dashboard = createDashboard({ path: "/snapshots", browser: fakeBrowser().browser });
    const stopFirst = dashboard.start();
    stopFirst();
    const stopSecond = dashboard.start();
    await vi.waitFor(() => expect(calls.some((u) => u.startsWith("/api/snapshots"))).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(calls.filter((u) => u === "/api/settings")).toHaveLength(1);
    stopSecond();
  });
});

describe("leaving the page", () => {
  it("warns before closing while an Issue Draft has unsaved edits, and stops warning when stopped", () => {
    backend();
    const { browser, guards, removed } = fakeBrowser();
    const issueEditor = new IssueEditor(async () => []);
    const dispose = vi.spyOn(issueEditor, "dispose");
    const dashboard = createDashboard({ browser, issueEditor });
    const stop = dashboard.start();
    expect(guards).toHaveLength(1);
    expect(guards[0]()).toBe(false);
    stop();
    expect(removed).toHaveBeenCalled();
    expect(dispose).toHaveBeenCalled();
  });
});
