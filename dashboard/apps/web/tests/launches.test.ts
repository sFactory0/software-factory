import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelChoice } from "@dashboard/types";
import { createLaunchFollower, createModelCatalog, DEFAULT_MODEL, requestRelaunch } from "@/lib/dashboard/launches";
import { launchBackend } from "./support/launch-backend";

const model = (provider: string, name: string, extra: Partial<ModelChoice> = {}): ModelChoice => ({
  provider,
  model: name,
  label: `${provider} ${name}`,
  is_default: false,
  thought_levels: [],
  ...extra,
});

function follower() {
  const publish = vi.fn();
  const refresh = vi.fn(async () => undefined);
  const setRequestId = vi.fn();
  const observer = createLaunchFollower({ publish, refresh, setRequestId });
  return { observer, publish, refresh, setRequestId };
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("model catalog", () => {
  it("publishes the models it loads and returns them", async () => {
    const items = [model("codex", "a"), model("antigravity", "gemini-4-hydrogen", { is_default: true })];
    vi.stubGlobal("fetch", vi.fn(async () => Response.json(items)));
    const catalog = createModelCatalog();
    await expect(catalog.load()).resolves.toEqual(items);
    expect(catalog.snapshot().models).toEqual(items);
  });

  it("keeps the built-in model when none can be loaded", async () => {
    const catalog = createModelCatalog();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json([])));
    await expect(catalog.load()).resolves.toBeNull();
    expect(catalog.snapshot().models).toEqual([DEFAULT_MODEL]);

    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    await expect(catalog.load()).rejects.toThrow("offline");
    expect(catalog.snapshot().models).toEqual([DEFAULT_MODEL]);
  });
});

describe("following a launch", () => {
  it("publishes progress, refreshes inventory when it ends, and can be dismissed", async () => {
    launchBackend("failed");
    const { observer, publish, refresh, setRequestId } = follower();
    await observer.track("req-9");
    expect(publish).toHaveBeenLastCalledWith(expect.objectContaining({ request: expect.objectContaining({ request_id: "req-9" }) }));
    expect(refresh).toHaveBeenCalledTimes(1);

    observer.dismiss();
    expect(publish).toHaveBeenLastCalledWith(null);
    expect(setRequestId).toHaveBeenLastCalledWith(null);
  });

  it("shows a ready launch without opening anything, and stops carrying it in the URL", async () => {
    launchBackend("ready");
    const { observer, publish, refresh, setRequestId } = follower();
    await observer.track("req-9");
    expect(publish).toHaveBeenLastCalledWith(expect.objectContaining({ request: expect.objectContaining({ status: "ready" }) }));
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(setRequestId).toHaveBeenLastCalledWith(null);
  });

  it("stops following when destroyed", async () => {
    vi.useFakeTimers();
    const calls = launchBackend("queued");
    const { observer } = follower();
    await observer.track("req-9");
    expect(calls).toHaveLength(1);
    observer.destroy();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls).toHaveLength(1);
  });
});

describe("relaunch request", () => {
  it("posts to the app's relaunch route, adding resume only when asked", async () => {
    const calls = launchBackend();
    await requestRelaunch("app 1");
    await requestRelaunch("app-1", { resume: true });
    expect(calls.map((c) => [c.url, c.init?.method])).toEqual([
      ["/api/apps/app%201/relaunch", "POST"],
      ["/api/apps/app-1/relaunch?resume=true", "POST"],
    ]);
  });
});
