import { afterEach, describe, expect, it, vi } from "vitest";
import type { BrowserPort } from "@/lib/dashboard/browser";
import { MODAL_PROFILE_STORAGE_KEY } from "@/lib/dashboard/modal-profile";
import { createDashboard } from "@/lib/dashboard";
import { IssueEditor } from "@/lib/issue-editor";
import { deferred } from "./support/render";

function fakeBrowser(remembered: Record<string, string> = {}) {
  const data = new Map(Object.entries(remembered));
  const guards: (() => boolean)[] = [];
  const removed = vi.fn();
  const browser: BrowserPort = {
    storage: { get: (k) => data.get(k) ?? null, set: (k, v) => void data.set(k, v) },
    guardUnload(shouldWarn) {
      guards.push(shouldWarn);
      return removed;
    },
  };
  return { browser, data, guards, removed };
}

function backend(overrides: Record<string, () => Response | Promise<Response>> = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    const key = Object.keys(overrides).find((prefix) => url.startsWith(prefix));
    if (key) return overrides[key]();
    if (url === "/api/profiles") return Response.json([{ name: "alpha", active: true }, { name: "beta", active: false }]);
    if (url === "/api/host-config") return Response.json({ settings: [], credentials: [] });
    if (url === "/api/host-config/modal-profiles") return Response.json({ profiles: [], default: null });
    if (url === "/api/modal-apps") return Response.json({ groups: [] });
    if (url === "/api/settings") return Response.json({ writing_model: "m", default_repository: "sFactory0/software-factory", org: "sFactory0", updated_at: null, options: [] });
    if (url === "/api/github/repos") return Response.json({ org: "sFactory0", refreshed_at: null, repos: [{ full_name: "sFactory0/software-factory", name: "software-factory", owner: "sFactory0", private: false, default_branch: "develop" }] });
    if (url === "/api/scratchpad/notes") return Response.json({ raw_directory: "raw", raw: [] });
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

  it("waits for Factory Settings before it loads Inventory", async () => {
    const settings = deferred<Response>();
    const calls = backend({ "/api/settings": () => settings.promise });
    const dashboard = createDashboard({ path: "/", browser: fakeBrowser().browser });
    const stop = dashboard.start();

    await vi.waitFor(() => expect(calls).toContain("/api/scratchpad/notes"));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(calls).not.toContain("/api/models");
    expect(inventoryCalls(calls)).toEqual([]);

    settings.resolve(Response.json({ writing_model: "m", default_repository: "sFactory0/software-factory", org: "sFactory0", updated_at: null, options: [] }));
    await vi.waitFor(() => expect(inventoryCalls(calls).length).toBeGreaterThan(0));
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

  it("loads Modal Profiles on startup but never reads Modal Apps or posts refresh or stop", async () => {
    const calls = backend();
    const dashboard = createDashboard({ path: "/settings", browser: fakeBrowser().browser });
    const stop = dashboard.start();
    await vi.waitFor(() => expect(calls).toContain("/api/host-config/modal-profiles"));
    await vi.waitFor(() => expect(calls.some((u) => u.startsWith("/api/snapshots"))).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(calls.filter((u) => u === "/api/host-config/modal-profiles")).toHaveLength(1);
    expect(dashboard.connections.snapshot().status).toBe("ready");
    expect(calls.filter((u) => u.startsWith("/api/modal-apps"))).toEqual([]);
    expect(dashboard.modalApps.snapshot()).toEqual({ groups: [], status: "idle", refreshing: false, stopping: null });
    stop();
  });

  it("starts Modal Apps unrefreshed on a full page load and keeps a refreshed list in the current page load", async () => {
    const calls = backend({
      "/api/modal-apps/refresh": () => Response.json({ groups: [] }),
    });
    const dashboard = createDashboard({ path: "/settings?section=modal", browser: fakeBrowser().browser });
    const stop = dashboard.start();
    await vi.waitFor(() => expect(calls.some((u) => u.startsWith("/api/snapshots"))).toBe(true));
    expect(calls.some((u) => u.startsWith("/api/modal-apps"))).toBe(false);

    expect(await dashboard.modalApps.refresh()).toEqual({ ok: true });
    expect(calls.filter((u) => u === "/api/modal-apps/refresh")).toHaveLength(1);
    expect(dashboard.modalApps.snapshot()).toMatchObject({ status: "ready", groups: [] });
    expect(calls.filter((u) => u === "/api/modal-apps")).toEqual([]);
    stop();

    const reloaded = createDashboard({ path: "/settings?section=modal", browser: fakeBrowser().browser });
    expect(reloaded.modalApps.snapshot()).toEqual({ groups: [], status: "idle", refreshing: false, stopping: null });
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
