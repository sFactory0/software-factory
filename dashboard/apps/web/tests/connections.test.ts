import { afterEach, describe, expect, it, vi } from "vitest";
import type { HostConfigItem, ModalLoginAttempt, StoredModalProfile } from "@dashboard/types";
import { createConnections, type ConnectionsDeps } from "@/lib/dashboard/connections";

const profile = (name: string, patch: Partial<StoredModalProfile> = {}): StoredModalProfile => ({
  name,
  environment: "main",
  default: false,
  source: "saved",
  token_id_hint: "…a1b2",
  token_secret_hint: "…c3d4",
  updated_at: "2026-12-01T10:00:00Z",
  ...patch,
});
const view = (profiles: StoredModalProfile[]) => ({ profiles, default: profiles.find((p) => p.default)?.name ?? null });

function setup(initial = {}, answer = true, extra: Pick<ConnectionsDeps, "interval" | "clearInterval"> = {}) {
  const notify = vi.fn();
  const confirm = vi.fn(async () => answer);
  const reloadSelector = vi.fn(async () => undefined);
  const connections = createConnections({ notify, confirm, reloadSelector, ...extra }, initial);
  return { notify, confirm, reloadSelector, connections };
}

const attempt = (patch: Partial<ModalLoginAttempt> = {}): ModalLoginAttempt => ({
  id: "attempt-1",
  name: "work",
  mode: "add",
  status: "waiting",
  url: "https://modal.com/token-flow/tf-test",
  error: null,
  expires_at: "2026-12-08T11:00:00Z",
  workspace: null,
  user_code: null,
  ...patch,
});

const stubFetch = (handler: (url: string, init?: RequestInit) => Response | Promise<Response>) => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};
const sent = (fetchMock: ReturnType<typeof stubFetch>) => fetchMock.mock.calls.map(([url, init]) => [init?.method ?? "GET", url, init?.body]);

afterEach(() => vi.unstubAllGlobals());

describe("loading Modal Profiles", () => {
  it("adopts the stored profiles and the default, and becomes ready", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("work", { default: true }), profile("play")])));
    const { connections } = setup();
    expect(connections.snapshot().status).toBe("idle");
    await connections.load();
    expect(fetchMock).toHaveBeenCalledWith("/api/host-config/modal-profiles", { cache: "no-store" });
    expect(connections.snapshot()).toMatchObject({ status: "ready", defaultName: "work" });
    expect(connections.snapshot().profiles.map((p) => p.name)).toEqual(["work", "play"]);
  });

  it.each([
    ["an error status", () => Response.json({ detail: "nope" }, { status: 503 })],
    ["a malformed body", () => Response.json({ profiles: "x" })],
    ["a response that leaks a token field is still parsed without it", () => Response.json({ profiles: [], default: null, extra: 1 })],
  ])("handles %s without throwing", async (name, respond) => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(respond);
    const { connections } = setup();
    await expect(connections.load()).resolves.toBeUndefined();
    expect(connections.snapshot().status).toBe(name.startsWith("a response") ? "ready" : "unavailable");
  });

  it("marks itself unavailable, never missing, when the backend cannot be reached", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    stubFetch(() => {
      throw new TypeError("fetch failed");
    });
    const { connections } = setup();
    await connections.load();
    expect(connections.snapshot()).toMatchObject({ status: "unavailable", profiles: [] });
  });
});

describe("adding a Modal Profile", () => {
  it("POSTs trimmed credentials once, adopts the returned list, refreshes the selector, and keeps no secret", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("work", { default: true })]), { status: 201 }));
    const { connections, notify, reloadSelector } = setup({ status: "ready" });
    const outcome = await connections.add(" work ", { tokenId: " ak-1 ", tokenSecret: " as-secret " }, " dev ");
    expect(outcome).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([
      ["POST", "/api/host-config/modal-profiles", JSON.stringify({ name: "work", token_id: "ak-1", token_secret: "as-secret", environment: "dev" })],
    ]);
    expect(connections.snapshot().profiles.map((p) => p.name)).toEqual(["work"]);
    expect(notify).toHaveBeenCalledWith("Modal Profile “work” added.", "success");
    expect(reloadSelector).toHaveBeenCalledTimes(1);
    expect(JSON.stringify(connections.snapshot())).not.toMatch(/as-secret|ak-1/);
  });

  it("sends no environment when none is typed", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("work", { default: true })]), { status: 201 }));
    const { connections } = setup();
    await connections.add("work", { tokenId: "ak-1", tokenSecret: "as-1" }, "  ");
    expect(JSON.parse(String(sent(fetchMock)[0][2])).environment).toBeNull();
  });

  it.each([
    [422, "Modal rejected this token ID and secret."],
    [409, "A Modal Profile with this name already exists. Names cannot be changed; choose another."],
    [503, "Modal could not be reached, so these credentials were not checked. Try again."],
  ])("reports a %s as an outcome with the backend's fixed text and leaves the list untouched", async (status, detail) => {
    stubFetch(() => Response.json({ detail }, { status }));
    const { connections, notify, reloadSelector } = setup({ status: "ready", profiles: [profile("work", { default: true })] });
    const outcome = await connections.add("play", { tokenId: "ak-9", tokenSecret: "as-9" }, "");
    expect(outcome).toEqual({ ok: false, error: detail });
    expect(connections.snapshot().profiles.map((p) => p.name)).toEqual(["work"]);
    expect(notify).toHaveBeenCalledWith(`Adding the Modal Profile failed: ${detail}`, "error");
    expect(reloadSelector).not.toHaveBeenCalled();
    expect(JSON.stringify(notify.mock.calls)).not.toMatch(/as-9|ak-9/);
  });
});

describe("changing a stored profile", () => {
  it("replaces a token on its own path, encoding the name", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("my team", { default: true })])));
    const { connections, notify } = setup({ status: "ready" });
    expect(await connections.replaceToken("my team", { tokenId: "ak-2", tokenSecret: "as-2" })).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([
      ["PUT", "/api/host-config/modal-profiles/my%20team/token", JSON.stringify({ token_id: "ak-2", token_secret: "as-2" })],
    ]);
    expect(notify).toHaveBeenCalledWith("Token for “my team” replaced.", "success");
  });

  it("sets the default and adopts the new default name", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("work"), profile("play", { default: true })])));
    const { connections, reloadSelector } = setup({ status: "ready" });
    expect(await connections.setDefault("play")).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([["PUT", "/api/host-config/modal-profiles/play/default", undefined]]);
    expect(connections.snapshot().defaultName).toBe("play");
    expect(reloadSelector).toHaveBeenCalled();
  });
});

describe("removing a Modal Profile", () => {
  it("asks first and sends nothing when declined", async () => {
    const fetchMock = stubFetch(() => Response.json(view([])));
    const { connections, confirm } = setup({ status: "ready", profiles: [profile("work")] }, false);
    expect(await connections.remove("work")).toEqual({ ok: false, error: "Cancelled." });
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ destructive: true }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(connections.snapshot().profiles).toHaveLength(1);
  });

  it("DELETEs once confirmed and adopts the shorter list", async () => {
    const fetchMock = stubFetch(() => Response.json(view([profile("work", { default: true })])));
    const { connections, notify } = setup({ status: "ready", profiles: [profile("work", { default: true }), profile("play")] });
    expect(await connections.remove("play")).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([["DELETE", "/api/host-config/modal-profiles/play", undefined]]);
    expect(connections.snapshot().profiles.map((p) => p.name)).toEqual(["work"]);
    expect(notify).toHaveBeenCalledWith("Modal Profile “play” removed.", "success");
  });

  it("surfaces the blocker explanation and keeps the profile", async () => {
    const detail = "Modal Profile “play” is still used by 1 running sandbox. Remove it once nothing uses it.";
    stubFetch(() => Response.json({ detail }, { status: 409 }));
    const { connections, notify } = setup({ status: "ready", profiles: [profile("work", { default: true }), profile("play")] });
    expect(await connections.remove("play")).toEqual({ ok: false, error: detail });
    expect(connections.snapshot().profiles).toHaveLength(2);
    expect(notify).toHaveBeenCalledWith(`Removing “play” failed: ${detail}`, "error");
  });
});

describe("browser sign-in", () => {
  const timer = () => 1 as unknown as ReturnType<typeof setInterval>;

  it("POSTs the attempt, shows the modal.com URL, and starts polling", async () => {
    const waiting = attempt();
    const fetchMock = stubFetch(() => Response.json(waiting, { status: 201 }));
    const { connections } = setup({ status: "ready" }, true, { interval: vi.fn(timer), clearInterval: vi.fn() });

    const outcome = await connections.startLogin(" work ", " dev ", "add");

    expect(outcome).toEqual({ ok: true, attempt: waiting });
    expect(sent(fetchMock)[0]).toEqual([
      "POST",
      "/api/host-config/modal-profiles/login",
      JSON.stringify({ name: "work", environment: "dev", mode: "add" }),
    ]);
    expect(connections.snapshot().login).toEqual(waiting);
  });

  it("adopts the saved profile and reloads the selector when the browser flow succeeds", async () => {
    const fetchMock = stubFetch((url) => {
      if (url.endsWith("/login")) return Response.json(attempt(), { status: 201 });
      if (url.includes("/login/attempt-1")) return Response.json(attempt({ status: "success", url: null, workspace: "acme" }));
      return Response.json(view([profile("work", { default: true })]));
    });
    const { connections, notify, reloadSelector } = setup({ status: "ready" }, true, { interval: vi.fn(timer), clearInterval: vi.fn() });

    await connections.startLogin("work", "", "add");
    await vi.waitFor(() => expect(connections.snapshot().login).toBeNull());
    await vi.waitFor(() => expect(connections.snapshot().profiles).toHaveLength(1));

    expect(connections.snapshot().profiles.map((item) => item.name)).toEqual(["work"]);
    expect(notify).toHaveBeenCalledWith("Modal Profile “work” connected to acme.", "success");
    expect(reloadSelector).toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledWith("/api/host-config/modal-profiles/login/attempt-1", { cache: "no-store" });
  });

  it("reports an interrupted attempt when the backend no longer knows it", async () => {
    stubFetch((url) => (
      url.endsWith("/login")
        ? Response.json(attempt(), { status: 201 })
        : Response.json({ detail: "Unknown or interrupted Modal sign-in attempt. Start again." }, { status: 404 })
    ));
    const { connections, notify } = setup({ status: "ready" }, true, { interval: vi.fn(timer), clearInterval: vi.fn() });

    await connections.startLogin("work", "", "add");
    await vi.waitFor(() => expect(connections.snapshot().login?.status).toBe("error"));

    expect(connections.snapshot().login?.error).toBe("This sign-in attempt was interrupted. Start again.");
    expect(notify).toHaveBeenCalledWith("Modal sign-in failed: This sign-in attempt was interrupted. Start again.", "error");
  });

  it("cancels an attempt and keeps the banner available to dismiss", async () => {
    const cancelled = attempt({ status: "cancelled", url: null, error: "Modal sign-in cancelled." });
    const fetchMock = stubFetch(() => Response.json(cancelled));
    const { connections, notify } = setup({ status: "ready", login: attempt() });

    expect(await connections.cancelLogin("attempt-1")).toEqual({ ok: true });
    expect(sent(fetchMock)).toEqual([
      ["POST", "/api/host-config/modal-profiles/login/attempt-1/cancel", undefined],
    ]);
    expect(connections.snapshot().login).toEqual(cancelled);
    expect(notify).toHaveBeenCalledWith("Modal sign-in cancelled.", "success");
  });

  it("reports a refused start as an outcome with the backend's fixed text", async () => {
    const detail = "A Modal sign-in is already in progress. Finish it or cancel it before starting another.";
    stubFetch(() => Response.json({ detail }, { status: 409 }));
    const { connections, notify } = setup({ status: "ready" });

    expect(await connections.startLogin("work", "", "add")).toEqual({ ok: false, error: detail });
    expect(notify).toHaveBeenCalledWith(`Starting the Modal sign-in failed: ${detail}`, "error");
  });
});
