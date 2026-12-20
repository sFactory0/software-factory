import { describe, expect, it, vi } from "vitest";
import type { QuotaState } from "@dashboard/types";
import {
  createQuotaState,
  type QuotaRequest,
  type QuotaTimers,
  type QuotaVisibility,
} from "@/lib/quota-state";
import { deferred } from "./support/render";

function activeRun(id: string): QuotaState["active_run"] {
  return {
    id,
    source: "manual",
    started_at: "2026-12-20T00:00:00Z",
    finished_at: null,
    status: "running",
    profiles: [],
    error: null,
  };
}

function saved(overrides: Partial<QuotaState> = {}): QuotaState {
  return {
    policy: {
      ping: { antigravity: true, codex: true, claude: true, opencode: true },
      interval_minutes: 30,
      no_ping: { enabled: false, start: "00:00", end: "06:00", timezone: "UTC" },
    },
    last_scheduled_at: null,
    next_scheduled_at: null,
    active_run: null,
    last_run: null,
    profiles: [],
    history: [],
    history_page: 1,
    history_page_size: 20,
    history_total: 0,
    settings_history: [],
    ...overrides,
  };
}

async function flush() {
  for (let index = 0; index < 10; index += 1) await Promise.resolve();
}

type TimerEntry = { id: number; at: number; interval: number | null; fn: () => void };

function fakeClock() {
  let now = 0;
  let nextId = 1;
  const timers = new Map<number, TimerEntry>();
  const port: QuotaTimers = {
    setTimeout(fn, ms) {
      const id = nextId++;
      timers.set(id, { id, at: now + ms, interval: null, fn });
      return id;
    },
    clearTimeout(handle) {
      timers.delete(handle as number);
    },
    setInterval(fn, ms) {
      const id = nextId++;
      timers.set(id, { id, at: now + ms, interval: ms, fn });
      return id;
    },
    clearInterval(handle) {
      timers.delete(handle as number);
    },
  };
  return {
    port,
    get size() {
      return timers.size;
    },
    async advance(ms: number) {
      const target = now + ms;
      for (;;) {
        const due = [...timers.values()]
          .filter((timer) => timer.at <= target)
          .sort((a, b) => a.at - b.at || a.id - b.id)[0];
        if (!due) break;
        now = due.at;
        if (due.interval === null) timers.delete(due.id);
        else due.at = now + due.interval;
        due.fn();
        await flush();
      }
      now = target;
      await flush();
    },
    flush,
  };
}

function fakeVisibility(initial: "visible" | "hidden" = "visible") {
  let state = initial;
  const listeners = new Set<() => void>();
  const port: QuotaVisibility = {
    isVisible: () => state === "visible",
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
  return {
    port,
    get listenerCount() {
      return listeners.size;
    },
    set(next: "visible" | "hidden") {
      state = next;
      for (const listener of [...listeners]) listener();
    },
  };
}

describe("saved quota polling", () => {
  it("reads saved quota state every 60s while visible, skips hidden tabs, rereads when visible, and cleans up", async () => {
    const request = vi.fn<QuotaRequest>(async () => Response.json(saved()));
    const clock = fakeClock();
    const visibility = fakeVisibility();
    const quota = createQuotaState({ request, timers: clock.port, visibility: visibility.port });
    const stop = quota.start();

    expect(request).not.toHaveBeenCalled();
    await clock.advance(0);
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenLastCalledWith("/api/quotas?page=1", { cache: "no-store" });

    await clock.advance(59_999);
    expect(request).toHaveBeenCalledTimes(1);
    await clock.advance(1);
    expect(request).toHaveBeenCalledTimes(2);

    visibility.set("hidden");
    expect(request).toHaveBeenCalledTimes(2);
    await clock.advance(60_000);
    expect(request).toHaveBeenCalledTimes(2);
    visibility.set("hidden");
    await clock.flush();
    expect(request).toHaveBeenCalledTimes(2);

    visibility.set("visible");
    await clock.flush();
    expect(request).toHaveBeenCalledTimes(3);

    stop();
    expect(visibility.listenerCount).toBe(0);
    expect(clock.size).toBe(0);
    await clock.advance(60_000);
    visibility.set("visible");
    await clock.flush();
    expect(request).toHaveBeenCalledTimes(3);
  });

  it("reads every 2s while a quota run is active, keeps one polling cycle, and skips hidden tabs", async () => {
    const request = vi.fn<QuotaRequest>(async () => Response.json(saved({ active_run: activeRun("run-1") })));
    const clock = fakeClock();
    const visibility = fakeVisibility();
    const quota = createQuotaState({ request, timers: clock.port, visibility: visibility.port });
    const stop = quota.start();

    await clock.advance(0);
    // The active-run transition restarts polling with its own initial read.
    expect(request).toHaveBeenCalledTimes(2);
    expect(visibility.listenerCount).toBe(1);
    expect(clock.size).toBe(1);
    request.mockClear();

    await clock.advance(1_999);
    expect(request).not.toHaveBeenCalled();
    await clock.advance(1);
    expect(request).toHaveBeenCalledTimes(1);
    await clock.advance(2_000);
    expect(request).toHaveBeenCalledTimes(2);

    visibility.set("hidden");
    await clock.advance(2_000);
    expect(request).toHaveBeenCalledTimes(2);

    stop();
    expect(visibility.listenerCount).toBe(0);
    expect(clock.size).toBe(0);
  });

  it("reschedules polling when active_run.id changes or the run ends", async () => {
    let runId: string | null = "run-1";
    const request = vi.fn<QuotaRequest>(async () =>
      Response.json(saved({ active_run: runId ? activeRun(runId) : null })),
    );
    const clock = fakeClock();
    const visibility = fakeVisibility();
    const quota = createQuotaState({ request, timers: clock.port, visibility: visibility.port });
    const stop = quota.start();

    await clock.advance(0);
    expect(request).toHaveBeenCalledTimes(2);
    request.mockClear();

    runId = "run-2";
    await clock.advance(2_000);
    // The interval read publishes the new run id and restarts polling with its own initial read.
    expect(request).toHaveBeenCalledTimes(2);
    expect(visibility.listenerCount).toBe(1);
    expect(clock.size).toBe(1);

    await clock.advance(1_999);
    expect(request).toHaveBeenCalledTimes(2);
    await clock.advance(1);
    expect(request).toHaveBeenCalledTimes(3);

    runId = null;
    await clock.advance(2_000);
    expect(request).toHaveBeenCalledTimes(5);
    request.mockClear();

    await clock.advance(59_999);
    expect(request).not.toHaveBeenCalled();
    await clock.advance(1);
    expect(request).toHaveBeenCalledTimes(1);

    stop();
    expect(visibility.listenerCount).toBe(0);
    expect(clock.size).toBe(0);
  });
});

describe("quota actions", () => {
  it("reloads the saved state and clamps history pages to 1 or greater", async () => {
    const request = vi.fn<QuotaRequest>(async (url) => {
      const page = Number(new URL(url, "http://factory.local").searchParams.get("page"));
      return Response.json(saved({ history_page: page }));
    });
    const quota = createQuotaState({ request });
    const refreshingStates: boolean[] = [];
    quota.subscribe(() => refreshingStates.push(quota.snapshot().refreshing));

    await quota.reload();
    expect(request).toHaveBeenLastCalledWith("/api/quotas?page=1", { cache: "no-store" });
    expect(quota.snapshot()).toMatchObject({
      state: saved({ history_page: 1 }),
      error: null,
      refreshing: false,
    });

    await quota.setHistoryPage(0);
    expect(request).toHaveBeenLastCalledWith("/api/quotas?page=1", { cache: "no-store" });
    await quota.setHistoryPage(3);
    expect(request).toHaveBeenLastCalledWith("/api/quotas?page=3", { cache: "no-store" });
    expect(quota.snapshot().state?.history_page).toBe(3);
    expect(quota.snapshot().refreshing).toBe(false);
    expect(refreshingStates).toContain(true);
  });

  it("posts a quota run to /api/quotas/refresh with its source and reloads the saved state", async () => {
    const pending = deferred<Response>();
    const request = vi.fn<QuotaRequest>(async (url) => {
      if (url === "/api/quotas/refresh") return pending.promise;
      return Response.json(saved({ history_page: 1 }));
    });
    const quota = createQuotaState({ request });

    const run = quota.run("check");
    expect(quota.snapshot().busy).toBe(true);
    expect(request).toHaveBeenLastCalledWith("/api/quotas/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: "check" }),
    });
    pending.resolve(Response.json({ ok: true }));
    await run;

    expect(quota.snapshot().busy).toBe(false);
    expect(quota.snapshot().error).toBeNull();
    expect(request).toHaveBeenLastCalledWith("/api/quotas?page=1", { cache: "no-store" });
  });

  it("ignores a slow earlier read after a newer page read has published", async () => {
    const slow = deferred<Response>();
    const newer = deferred<Response>();
    const request = vi.fn<QuotaRequest>((url) =>
      url.endsWith("page=1") ? slow.promise : newer.promise,
    );
    const quota = createQuotaState({ request });

    const first = quota.reload();
    const second = quota.setHistoryPage(2);
    expect(request).toHaveBeenCalledTimes(2);

    newer.resolve(Response.json(saved({ history_page: 2 })));
    await second;
    expect(quota.snapshot().state?.history_page).toBe(2);
    expect(quota.snapshot().refreshing).toBe(false);

    slow.resolve(Response.json(saved({ history_page: 1 })));
    await first;
    expect(quota.snapshot().state?.history_page).toBe(2);
    expect(quota.snapshot().refreshing).toBe(false);
  });

  it("surfaces saved-read and action failure messages while preserving the previous state", async () => {
    let readFails = false;
    const request = vi.fn<QuotaRequest>(async (url) => {
      if (url === "/api/quotas/refresh") {
        return Response.json({ detail: "Provider busy" }, { status: 409 });
      }
      if (readFails) return Response.json({ detail: "Control plane unavailable" }, { status: 503 });
      return Response.json(saved({ history_page: 1 }));
    });
    const quota = createQuotaState({ request });

    await quota.reload();
    const loaded = quota.snapshot().state;
    expect(loaded).toEqual(saved({ history_page: 1 }));

    readFails = true;
    await quota.reload();
    expect(quota.snapshot().state).toBe(loaded);
    expect(quota.snapshot().error).toBe("Control plane unavailable");
    expect(quota.snapshot().refreshing).toBe(false);

    await quota.run("manual");
    expect(quota.snapshot().error).toBe("Provider busy");
    expect(quota.snapshot().busy).toBe(false);
  });
});
