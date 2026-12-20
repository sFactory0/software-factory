import type { QuotaState } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

/** Saved-state reads every 60s when idle and every 2s while a quota run is progressing (ADR 0199). */
const QUOTA_IDLE_POLL_MS = 60_000;
const QUOTA_ACTIVE_POLL_MS = 2_000;

export interface QuotaSnapshot {
  state: QuotaState | null;
  error: string | null;
  busy: boolean;
  refreshing: boolean;
}

export type QuotaRequest = (url: string, init?: RequestInit) => Promise<Response>;

export interface QuotaTimers {
  setTimeout(handler: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
  setInterval(handler: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
}

export interface QuotaVisibility {
  isVisible(): boolean;
  subscribe(listener: () => void): () => void;
}

export interface QuotaDeps {
  /** Fetches `/api/quotas` URLs; tests pass a fake request. */
  request?: QuotaRequest;
  /** Timer seam; tests pass a controllable clock. */
  timers?: QuotaTimers;
  /** Tab visibility seam; tests pass a fake. */
  visibility?: QuotaVisibility;
}

export interface QuotaModule {
  snapshot(): QuotaSnapshot;
  subscribe(listener: () => void): () => void;
  reload(): Promise<void>;
  run(source: "manual" | "check"): Promise<void>;
  setHistoryPage(page: number): Promise<void>;
  /** Begin saved-state polling; returns a cleanup that clears its timers and visibility listener. */
  start(): () => void;
}

const systemTimers: QuotaTimers = {
  setTimeout: (handler, ms) => setTimeout(handler, ms),
  clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
  setInterval: (handler, ms) => setInterval(handler, ms),
  clearInterval: (handle) => clearInterval(handle as ReturnType<typeof setInterval>),
};

const documentVisibility: QuotaVisibility = {
  isVisible: () => document.visibilityState === "visible",
  subscribe(listener) {
    document.addEventListener("visibilitychange", listener);
    return () => document.removeEventListener("visibilitychange", listener);
  },
};

export function createQuotaState(deps: QuotaDeps = {}): QuotaModule {
  const request: QuotaRequest = deps.request ?? ((url, init) => fetch(url, init));
  const timers = deps.timers ?? systemTimers;
  const visibility = deps.visibility ?? documentVisibility;

  let view: QuotaSnapshot = { state: null, error: null, busy: false, refreshing: false };
  const listeners = new Set<() => void>();

  function publish(patch: Partial<QuotaSnapshot>) {
    const keys = Object.keys(patch) as Array<keyof QuotaSnapshot>;
    if (keys.every((key) => Object.is(view[key], patch[key]))) return;
    view = { ...view, ...patch };
    for (const listener of [...listeners]) listener();
  }

  let historyPage = 1;
  let requestId = 0;
  let inFlight: { page: number; id: number } | null = null;

  let polling = false;
  let activeRunId: string | undefined;
  let initialTimer: unknown = null;
  let intervalTimer: unknown = null;
  let unsubscribeVisibility: (() => void) | null = null;

  function clearPolling() {
    if (initialTimer !== null) {
      timers.clearTimeout(initialTimer);
      initialTimer = null;
    }
    if (intervalTimer !== null) {
      timers.clearInterval(intervalTimer);
      intervalTimer = null;
    }
    if (unsubscribeVisibility !== null) {
      unsubscribeVisibility();
      unsubscribeVisibility = null;
    }
  }

  function beginPolling() {
    clearPolling();
    activeRunId = view.state?.active_run?.id;
    initialTimer = timers.setTimeout(() => {
      initialTimer = null;
      void load();
    }, 0);
    intervalTimer = timers.setInterval(() => {
      if (visibility.isVisible()) void load();
    }, activeRunId ? QUOTA_ACTIVE_POLL_MS : QUOTA_IDLE_POLL_MS);
    unsubscribeVisibility = visibility.subscribe(() => {
      if (visibility.isVisible()) void load();
    });
  }

  async function load({ manual = false, force = false }: { manual?: boolean; force?: boolean } = {}) {
    const page = historyPage;
    if (!force && inFlight?.page === page) return;
    const id = ++requestId;
    inFlight = { page, id };
    if (manual) publish({ refreshing: true });
    try {
      const response = await request(`/api/quotas?page=${page}`, { cache: "no-store" });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      const next: QuotaState = await response.json();
      if (id !== requestId) return;
      historyPage = next.history_page;
      publish({ state: next, error: null });
      if (polling && next.active_run?.id !== activeRunId) beginPolling();
    } catch (err) {
      if (id === requestId) publish({ error: err instanceof Error ? err.message : "Quota status unavailable" });
    } finally {
      if (id === requestId) {
        inFlight = null;
        publish({ refreshing: false });
      }
    }
  }

  async function post(path: string, payload: object) {
    publish({ busy: true, error: null });
    try {
      const response = await request(`/api/quotas/${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error((await extractApiError(response)).message);
      await load({ force: true });
    } catch (err) {
      publish({ error: err instanceof Error ? err.message : "Quota action failed" });
    } finally {
      publish({ busy: false });
    }
  }

  function start(): () => void {
    polling = true;
    beginPolling();
    let stopped = false;
    return () => {
      if (stopped) return;
      stopped = true;
      polling = false;
      activeRunId = undefined;
      clearPolling();
    };
  }

  return {
    snapshot: () => view,
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    reload: () => load({ manual: true }),
    run: (source) => post("refresh", { source }),
    setHistoryPage: async (page) => {
      historyPage = Math.max(1, page);
      await load({ manual: true });
    },
    start,
  };
}
