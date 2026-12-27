import { afterEach, describe, expect, it, vi } from "vitest";
import { createModalApps, type ModalAppsDeps } from "@/lib/dashboard/modal-apps";
import type { ConfirmOptions } from "@/lib/dashboard/feedback";
import type { ModalAppRow, ModalAppsGroup } from "@dashboard/types";

const app = (appId = "ap-1", patch: Partial<ModalAppRow> = {}): ModalAppRow => ({
  app_id: appId,
  name: `App ${appId}`,
  state: "deployed",
  created_at: "2026-12-01T10:00:00Z",
  deployed_at: "2026-12-02T10:00:00Z",
  functions_count: 2,
  servers_count: 1,
  error: null,
  ...patch,
});

const group = (profile = "alpha", patch: Partial<ModalAppsGroup> = {}): ModalAppsGroup => ({
  profile,
  environment: "main",
  available: true,
  apps: [app()],
  refreshed_at: "2026-12-27T10:00:00Z",
  attempted_at: "2026-12-27T10:00:00Z",
  error: null,
  ...patch,
});

const view = (groups: ModalAppsGroup[]) => ({ groups });

function setup(initial = {}, answer = true) {
  const notify = vi.fn();
  const confirm = vi.fn(async (_options: ConfirmOptions) => answer);
  const deps: ModalAppsDeps = { notify, confirm };
  const modalApps = createModalApps(deps, initial);
  return { notify, confirm, modalApps };
}

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};
const sent = (fetchMock: ReturnType<typeof stubFetch>) =>
  fetchMock.mock.calls.map(([url, init]) => [init?.method ?? "GET", url, init?.body]);

afterEach(() => vi.unstubAllGlobals());

describe("loading saved Modal Apps", () => {
  it("reads saved snapshots with GET only and becomes ready", async () => {
    const fetchMock = stubFetch(() =>
      Response.json(view([group("alpha", { apps: [app("ap-1"), app("ap-2")] }), group("beta")])),
    );
    const { modalApps } = setup();
    expect(modalApps.snapshot().status).toBe("idle");

    await modalApps.load();

    expect(fetchMock).toHaveBeenCalledWith("/api/modal-apps", { cache: "no-store" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(modalApps.snapshot()).toMatchObject({ status: "ready", refreshing: false, stopping: null });
    expect(modalApps.snapshot().groups.map((item) => item.profile)).toEqual(["alpha", "beta"]);
  });

  it.each([
    ["an error status", () => Response.json({ detail: "nope" }, { status: 503 })],
    ["a malformed body", () => Response.json({ groups: "x" })],
    ["a thrown fetch", () => { throw new TypeError("fetch failed"); }],
  ])("marks itself unavailable on %s without throwing", async (_name, respond) => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(respond);
    const { modalApps } = setup();
    await expect(modalApps.load()).resolves.toBeUndefined();
    expect(modalApps.snapshot().status).toBe("unavailable");
  });

  it("never sets polling timers", async () => {
    const interval = vi.fn();
    vi.stubGlobal("setInterval", interval);
    stubFetch(() => Response.json(view([])));
    const { modalApps } = setup();
    await modalApps.load();
    expect(interval).not.toHaveBeenCalled();
  });
});

describe("explicit Refresh Modal Apps", () => {
  it("POSTs refresh, adopts the updated view, and notifies success", async () => {
    const next = view([group("alpha", { apps: [app("ap-new")] })]);
    const fetchMock = stubFetch(() => Response.json(next));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("old")] });

    const outcome = await modalApps.refresh();

    expect(outcome).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([["POST", "/api/modal-apps/refresh", undefined]]);
    expect(modalApps.snapshot().groups).toEqual(next.groups);
    expect(modalApps.snapshot().refreshing).toBe(false);
    expect(notify).toHaveBeenCalledWith("Modal Apps refreshed.", "success");
  });

  it("reports a group error but still adopts the returned view", async () => {
    const next = view([group("alpha", {
      apps: [app("ap-1")],
      error: "Modal Apps could not be refreshed. Try again.",
      attempted_at: "2026-12-27T10:05:00Z",
    })]);
    stubFetch(() => Response.json(next));
    const { modalApps, notify } = setup({ status: "ready", groups: [] });

    expect(await modalApps.refresh()).toEqual({ ok: true });
    expect(modalApps.snapshot().groups[0].error).toContain("could not be refreshed");
    expect(notify).toHaveBeenCalledWith("Modal Apps refreshed; 1 Profile could not be refreshed.", "error");
  });

  it("reports a failed refresh with the backend fixed text and keeps previous groups", async () => {
    stubFetch(() => Response.json({ detail: "Modal Profiles could not be read, so Modal Apps are unavailable." }, { status: 503 }));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("alpha")] });

    const outcome = await modalApps.refresh();

    expect(outcome).toEqual({ ok: false, error: "Modal Profiles could not be read, so Modal Apps are unavailable." });
    expect(modalApps.snapshot().groups).toEqual([group("alpha")]);
    expect(modalApps.snapshot().refreshing).toBe(false);
    expect(notify).toHaveBeenCalledWith(
      "Refreshing Modal Apps failed: Modal Profiles could not be read, so Modal Apps are unavailable.",
      "error",
    );
  });

  it("uses fixed text when the refresh response is malformed", async () => {
    stubFetch(() => Response.json({ groups: "bad" }));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("alpha")] });

    const outcome = await modalApps.refresh();

    expect(outcome).toEqual({ ok: false, error: "The refresh request failed." });
    expect(modalApps.snapshot().groups).toEqual([group("alpha")]);
    expect(notify).toHaveBeenCalledWith("Refreshing Modal Apps failed: The refresh request failed.", "error");
  });
});

describe("Stop App and Stop selected", () => {
  const stopResponse = (results: Array<{ app_id: string; ok: boolean; error: string | null }>, groups: ModalAppsGroup[]) => ({
    profile: "alpha",
    results,
    groups,
  });

  it("asks for destructive confirmation naming Apps, Profile, containers/sandboxes, Functions and Servers; declining sends nothing", async () => {
    const fetchMock = stubFetch(() => Response.json(stopResponse([], [group()])));
    const { modalApps, confirm } = setup({ status: "ready", groups: [group("alpha", { apps: [app("ap-1", { name: "billing" })] })] }, false);

    const outcome = await modalApps.stop("alpha", ["ap-1"]);

    expect(outcome).toEqual({ ok: false, error: "Cancelled." });
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ destructive: true, confirmLabel: "Stop App" }));
    const options = confirm.mock.calls[0][0];
    expect(options.title).toContain("billing");
    expect(options.message).toContain("billing");
    expect(options.message).toContain("alpha");
    expect(options.message).toMatch(/containers and sandboxes/i);
    expect(options.message).toMatch(/terminated/i);
    expect(options.message).toMatch(/Functions \(2\)/);
    expect(options.message).toMatch(/Servers \(1\)/);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(modalApps.snapshot().groups[0].apps).toHaveLength(1);
  });

  it("omits the Functions/Servers warning when selected Apps have none", async () => {
    stubFetch(() => Response.json(stopResponse([], [])));
    const { modalApps, confirm } = setup({
      status: "ready",
      groups: [group("alpha", { apps: [app("ap-1", { name: "plain", functions_count: 0, servers_count: 0 })] })],
    }, false);

    await modalApps.stop("alpha", ["ap-1"]);

    const options = confirm.mock.calls[0][0];
    expect(options.message).toContain("plain");
    expect(options.message).not.toMatch(/Functions|Servers/);
  });

  it("POSTs profile and deduped app_ids once confirmed, adopts updated groups, and notifies success", async () => {
    const remaining = group("alpha", { apps: [app("ap-2")] });
    const fetchMock = stubFetch(() => Response.json(stopResponse([
      { app_id: "ap-2", ok: true, error: null },
      { app_id: "ap-1", ok: true, error: null },
    ], [remaining])));
    const { modalApps, notify, confirm } = setup({
      status: "ready",
      groups: [group("alpha", { apps: [app("ap-1"), app("ap-2")] })],
    });

    const outcome = await modalApps.stop("alpha", ["ap-2", "ap-1", "ap-2"]);

    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ confirmLabel: "Stop selected (2)", destructive: true }));
    expect(outcome).toEqual({
      ok: true,
      results: [
        { app_id: "ap-2", ok: true, error: null },
        { app_id: "ap-1", ok: true, error: null },
      ],
    });
    expect(sent(fetchMock)).toEqual([[
      "POST",
      "/api/modal-apps/stop",
      JSON.stringify({ profile: "alpha", app_ids: ["ap-2", "ap-1"] }),
    ]]);
    expect(modalApps.snapshot().groups).toEqual([remaining]);
    expect(modalApps.snapshot().stopping).toBeNull();
    expect(notify).toHaveBeenCalledWith("Stopped 2 Modal Apps in “alpha”.", "success");
  });

  it("keeps failed rows with fixed per-App errors in the adopted view and notifies the partial outcome", async () => {
    const remaining = group("alpha", {
      apps: [
        app("ap-2", { error: "The App could not be stopped. Try again." }),
        app("ap-3"),
      ],
    });
    stubFetch(() => Response.json(stopResponse([
      { app_id: "ap-1", ok: true, error: null },
      { app_id: "ap-2", ok: false, error: "The App could not be stopped. Try again." },
    ], [remaining])));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("alpha")] });

    const outcome = await modalApps.stop("alpha", ["ap-1", "ap-2"]);

    expect(outcome).toEqual({
      ok: true,
      results: [
        { app_id: "ap-1", ok: true, error: null },
        { app_id: "ap-2", ok: false, error: "The App could not be stopped. Try again." },
      ],
    });
    expect(modalApps.snapshot().groups).toEqual([remaining]);
    expect(notify).toHaveBeenCalledWith(
      "Stopped 1 of 2 Modal Apps in “alpha”; failures remain listed.",
      "error",
    );
  });

  it("reports a failed stop request with backend fixed text and keeps previous groups", async () => {
    stubFetch(() => Response.json({ detail: "Modal could not be reached. Try again." }, { status: 503 }));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("alpha")] });

    const outcome = await modalApps.stop("alpha", ["ap-1"]);

    expect(outcome).toEqual({ ok: false, error: "Modal could not be reached. Try again." });
    expect(modalApps.snapshot().groups).toEqual([group("alpha")]);
    expect(modalApps.snapshot().stopping).toBeNull();
    expect(notify).toHaveBeenCalledWith("Stopping the selected Modal Apps failed: Modal could not be reached. Try again.", "error");
  });

  it("returns fixed text when the stop response is malformed", async () => {
    stubFetch(() => Response.json({ results: "bad" }));
    const { modalApps, notify } = setup({ status: "ready", groups: [group("alpha")] });

    const outcome = await modalApps.stop("alpha", ["ap-1"]);

    expect(outcome).toEqual({ ok: false, error: "The stop request failed." });
    expect(notify).toHaveBeenCalledWith(
      "Stopping the selected Modal Apps failed: The stop request failed.",
      "error",
    );
  });

  it("refuses an empty selection before confirmation or fetch", async () => {
    const fetchMock = stubFetch(() => Response.json(stopResponse([], [])));
    const { modalApps, confirm } = setup({ status: "ready", groups: [group("alpha")] });
    expect(await modalApps.stop("alpha", [])).toEqual({ ok: false, error: "Select at least one App to stop." });
    expect(confirm).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
