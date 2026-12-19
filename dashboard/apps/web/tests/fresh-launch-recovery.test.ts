import { describe, expect, it, vi } from "vitest";
import type { LaunchResponse } from "@dashboard/types";
import {
  LAUNCH_RECONNECTING_MESSAGE,
  LAUNCH_RETRY_BACKOFF_MS,
  LAUNCH_STREAM_TIMEOUT_MESSAGE,
  decideLaunchRecord,
  isStreamTimeoutError,
  mergeLaunchLogs,
  recoverLaunch,
  waitForRetry,
  type LaunchFetch,
  type LaunchHostDirectFetch,
  type LaunchRecoveryCallbacks,
  type LaunchRecord,
} from "@/lib/launch-recovery";
import type { LaunchRefusal } from "@/lib/sign-ins/launch-accounts";

function launchResponse(): LaunchResponse {
  return {
    sandbox_id: "sb-modal-1",
    app_name: "demo",
    sandbox_name: "demo-1",
    t3_persist: false,
    cloudflare_enabled: true,
    sops_enabled: false,
    is_vm: false,
  };
}

function launchRecordResponse(fields: Partial<LaunchRecord> & { status: string }): Response {
  return Response.json({
    launch_id: "launch-modal-1",
    phase: "queued",
    label: "Queued launch",
    logs: [],
    response: null,
    error: null,
    error_detail: null,
    profile: "alpha",
    sandbox_id: null,
    sandbox_name: null,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...fields,
  });
}

function sseResponse(events: unknown[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      }
      controller.close();
    },
  });
  return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
}

type FetchStep = Response | Error | ((input: RequestInfo | URL, init?: RequestInit) => Response);

function scriptedFetch(steps: FetchStep[]) {
  const calls: Array<{ url: string; method: string }> = [];
  const remaining = [...steps];
  const fetchImpl: LaunchFetch = async (input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    calls.push({ url, method: (init?.method ?? "GET").toUpperCase() });
    const next = remaining.shift();
    if (!next) throw new Error(`Unexpected fetch: ${url}`);
    if (next instanceof Error) throw next;
    if (typeof next === "function") return next(input, init);
    return next;
  };
  return { fetchImpl, calls, remaining: () => remaining.length };
}

function scriptedHostDirect(steps: Array<Response | Error>) {
  const calls: Array<{ path: string; method: string }> = [];
  const remaining = [...steps];
  const hostDirectFetch: LaunchHostDirectFetch = async (path, init) => {
    calls.push({ path, method: (init?.method ?? "GET").toUpperCase() });
    const next = remaining.shift();
    if (!next) throw new Error(`Unexpected stream: ${path}`);
    if (next instanceof Error) throw next;
    return next;
  };
  return { hostDirectFetch, calls, remaining: () => remaining.length };
}

function createCallbacks() {
  const seen = {
    started: [] as Array<{ launchId: string; launchApi: string | null }>,
    logs: [] as string[][],
    reconnecting: [] as boolean[],
    cleared: 0,
    launched: [] as Array<{ response: LaunchResponse; logs: string[] }>,
    failures: [] as Array<{ refusal: LaunchRefusal; logs: string[] }>,
    cancelled: [] as Array<{
      kind: "cancelled" | "cleanup_pending";
      detail: string;
      logs: string[];
    }>,
    unavailable: [] as string[],
  };
  const callbacks: LaunchRecoveryCallbacks = {
    onStarted: (started) => seen.started.push(started),
    onLogs: (logs) => seen.logs.push(logs),
    onReconnecting: (value) => seen.reconnecting.push(value),
    onClearAttempt: () => {
      seen.cleared += 1;
    },
    onLaunched: (response, logs) => seen.launched.push({ response, logs }),
    onFailure: (refusal, logs) => seen.failures.push({ refusal, logs }),
    onCancelled: (kind, detail, logs) => seen.cancelled.push({ kind, detail, logs }),
    onUnavailable: (message) => seen.unavailable.push(message),
  };
  return { seen, callbacks };
}

function recordWaits() {
  const waits: number[] = [];
  const signals: Array<AbortSignal | undefined> = [];
  const wait = async (ms: number, signal?: AbortSignal) => {
    waits.push(ms);
    signals.push(signal);
  };
  return { waits, signals, wait };
}

describe("fresh launch recovery", () => {
  it("reconnects a saved Modal launch after a transient GET failure without POSTing again", async () => {
    const response = launchResponse();
    const fetch = scriptedFetch([
      new TypeError("Failed to fetch"),
      launchRecordResponse({
        status: "ready",
        logs: ["Creating sandbox", "Ready"],
        response,
      }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { waits, wait } = recordWaits();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(fetch.calls).toEqual([
      { url: "/api/modal-launches/launch-modal-1", method: "GET" },
      { url: "/api/modal-launches/launch-modal-1", method: "GET" },
    ]);
    expect(fetch.calls.some((call) => call.url === "/api/sandboxes/stream")).toBe(false);
    expect(fetch.calls.every((call) => call.method === "GET")).toBe(true);
    expect(host.calls).toEqual([]);
    expect(waits).toEqual([1000]);
    expect(seen.reconnecting).toEqual([true, false]);
    expect(seen.launched).toHaveLength(1);
    expect(seen.launched[0].response).toEqual(response);
    expect(seen.launched[0].logs).toEqual(["Creating sandbox", "Ready"]);
    expect(seen.cleared).toBe(1);
    expect(seen.failures).toEqual([]);
    expect(seen.unavailable).toEqual([]);
  });

  it("clears the saved attempt when GET confirms it is gone with 404", async () => {
    const fetch = scriptedFetch([
      Response.json({ detail: "This launch is no longer available." }, { status: 404 }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { waits, wait } = recordWaits();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-missing",
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(fetch.calls).toEqual([{ url: "/api/modal-launches/launch-missing", method: "GET" }]);
    expect(waits).toEqual([]);
    expect(host.calls).toEqual([]);
    expect(seen.reconnecting).toEqual([false]);
    expect(seen.cleared).toBe(1);
    expect(seen.unavailable).toEqual(["This launch is no longer available."]);
    expect(seen.failures).toEqual([]);
    expect(seen.launched).toEqual([]);
  });

  it("reconnects after a stream closes before terminal and re-follows without duplicate logs", async () => {
    const response = launchResponse();
    const fetch = scriptedFetch([
      launchRecordResponse({
        status: "running",
        phase: "provisioning",
        label: "Provisioning",
        logs: ["step 1", "step 2"],
      }),
      launchRecordResponse({
        status: "running",
        phase: "provisioning",
        label: "Provisioning",
        logs: ["step 1", "step 2", "step 3"],
      }),
    ]);
    const host = scriptedHostDirect([
      sseResponse([
        { type: "started", launch_id: "launch-modal-1", launch_api: "/api/modal-launches" },
        { type: "log", message: "step 1" },
        { type: "log", message: "step 2" },
        { type: "log", message: "step 3" },
      ]),
      sseResponse([
        { type: "started", launch_id: "launch-modal-1", launch_api: "/api/modal-launches" },
        { type: "log", message: "step 1" },
        { type: "log", message: "step 2" },
        { type: "log", message: "step 3" },
        { type: "log", message: "step 4" },
        { type: "done", response },
      ]),
    ]);
    const { seen, callbacks } = createCallbacks();
    const { waits, wait } = recordWaits();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      initialLogs: ["Initiating sandbox launch pipeline...", "step 1"],
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(fetch.calls).toHaveLength(2);
    expect(fetch.calls.every((call) => call.url === "/api/modal-launches/launch-modal-1")).toBe(true);
    expect(host.calls.map((call) => call.path)).toEqual([
      "/api/modal-launches/launch-modal-1/stream",
      "/api/modal-launches/launch-modal-1/stream",
    ]);
    expect(waits).toEqual([1000]);
    expect(seen.reconnecting).toEqual([false, true, false]);
    expect(seen.launched).toHaveLength(1);
    expect(seen.launched[0].response).toEqual(response);
    expect(seen.launched[0].logs).toEqual([
      "Initiating sandbox launch pipeline...",
      "step 1",
      "step 2",
      "step 3",
      "step 4",
    ]);
    for (const line of ["step 1", "step 2", "step 3", "step 4"]) {
      expect(seen.launched[0].logs.filter((entry) => entry === line)).toHaveLength(1);
    }
    expect(seen.cleared).toBe(1);
    expect(fetch.remaining()).toBe(0);
    expect(host.remaining()).toBe(0);
  });

  it("reports a failed record's structured account refusal without throwing", async () => {
    const refusal = {
      code: "sign_in_unavailable",
      message: "The selected Codex account Work is unavailable (all_in_use).",
      provider: "codex",
      account_id: "a-work",
      account_name: "Work",
      reason: "all_in_use",
    };
    const fetch = scriptedFetch([
      launchRecordResponse({
        status: "failed",
        phase: "failed",
        label: "Launch failed",
        logs: ["step 1"],
        error: refusal.message,
        error_detail: refusal,
      }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { waits, wait } = recordWaits();

    await expect(
      recoverLaunch({
        launchApi: "/api/modal-launches",
        launchId: "launch-modal-1",
        fetch: fetch.fetchImpl,
        hostDirectFetch: host.hostDirectFetch,
        wait,
        callbacks,
      }),
    ).resolves.toBeUndefined();

    expect(seen.failures).toHaveLength(1);
    expect(seen.failures[0].refusal).toEqual({
      kind: "account",
      provider: "codex",
      accountId: "a-work",
      accountName: "Work",
      reason: "all_in_use",
      message: refusal.message,
    });
    expect(seen.failures[0].logs).toEqual(["step 1"]);
    expect(seen.cleared).toBe(1);
    expect(seen.launched).toEqual([]);
    expect(seen.unavailable).toEqual([]);
    expect(waits).toEqual([]);
    expect(host.calls).toEqual([]);
  });

  it("reports a confirmed failed record with a normal error once and clears the attempt", async () => {
    const fetch = scriptedFetch([
      launchRecordResponse({
        status: "failed",
        phase: "failed",
        label: "Launch failed",
        logs: ["step 1", "step 2"],
        error: "The sandbox quota was exceeded.",
        error_detail: null,
      }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { wait } = recordWaits();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(seen.failures).toHaveLength(1);
    expect(seen.failures[0].refusal).toEqual({
      kind: "message",
      message: "The sandbox quota was exceeded.",
    });
    expect(seen.failures[0].logs).toEqual(["step 1", "step 2"]);
    expect(seen.cleared).toBe(1);
    expect(seen.launched).toEqual([]);
    expect(seen.unavailable).toEqual([]);
    expect(host.calls).toEqual([]);
  });

  it("returns a ready record once with merged logs and clears the attempt", async () => {
    const response = launchResponse();
    const fetch = scriptedFetch([
      launchRecordResponse({
        status: "ready",
        phase: "ready",
        label: "Ready",
        logs: ["step 1", "step 2"],
        response,
      }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { waits, wait } = recordWaits();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      initialLogs: ["Initiating sandbox launch pipeline...", "step 1"],
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(seen.launched).toHaveLength(1);
    expect(seen.launched[0]).toEqual({
      response,
      logs: ["Initiating sandbox launch pipeline...", "step 1", "step 2"],
    });
    expect(seen.cleared).toBe(1);
    expect(seen.failures).toEqual([]);
    expect(seen.unavailable).toEqual([]);
    expect(waits).toEqual([]);
    expect(host.calls).toEqual([]);
  });

  it("clears cancelled and cleanup_pending records with their confirmed detail", async () => {
    for (const [kind, fields] of [
      ["cancelled", { status: "cancelled", error: "Stopped by operator." }],
      [
        "cleanup_pending",
        { status: "cleanup_pending", error: "Cleanup is pending on the device." },
      ],
    ] as const) {
      const fetch = scriptedFetch([
        launchRecordResponse({
          ...fields,
          logs: ["step 1"],
        }),
      ]);
      const host = scriptedHostDirect([]);
      const { seen, callbacks } = createCallbacks();
      const { wait } = recordWaits();

      await recoverLaunch({
        launchApi: "/api/modal-launches",
        launchId: "launch-modal-1",
        fetch: fetch.fetchImpl,
        hostDirectFetch: host.hostDirectFetch,
        wait,
        callbacks,
      });

      expect(seen.cancelled).toEqual([
        { kind, detail: fields.error, logs: ["step 1"] },
      ]);
      expect(seen.cleared).toBe(1);
      expect(seen.launched).toEqual([]);
      expect(seen.failures).toEqual([]);
      expect(host.calls).toEqual([]);
    }
  });

  it("retries transient failures with bounded backoff and forwards the abort signal", async () => {
    const response = launchResponse();
    const fetch = scriptedFetch([
      new Error("offline"),
      new Error("offline"),
      new Error("offline"),
      new Error("offline"),
      new Error("offline"),
      launchRecordResponse({ status: "ready", response, logs: [] }),
    ]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const { waits, signals, wait } = recordWaits();
    const controller = new AbortController();

    await recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      signal: controller.signal,
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });

    expect(LAUNCH_RETRY_BACKOFF_MS).toEqual([1000, 2000, 4000, 5000]);
    expect(LAUNCH_RECONNECTING_MESSAGE).toContain("Reconnecting…");
    expect(waits).toEqual([1000, 2000, 4000, 5000, 5000]);
    expect(signals.every((signal) => signal === controller.signal)).toBe(true);
    expect(seen.reconnecting).toEqual([true, false]);
    expect(seen.launched).toHaveLength(1);
    expect(seen.cleared).toBe(1);
  });

  it("stops retrying without clearing the attempt when aborted during a backoff wait", async () => {
    const fetch = scriptedFetch([new Error("offline")]);
    const host = scriptedHostDirect([]);
    const { seen, callbacks } = createCallbacks();
    const controller = new AbortController();
    let waitStarted: (() => void) | undefined;
    const started = new Promise<void>((resolve) => {
      waitStarted = resolve;
    });
    const wait = (_ms: number, signal?: AbortSignal) => {
      waitStarted?.();
      return new Promise<void>((_, reject) => {
        if (signal?.aborted) {
          const error = new Error("Aborted");
          error.name = "AbortError";
          reject(error);
          return;
        }
        signal?.addEventListener(
          "abort",
          () => {
            const error = new Error("Aborted");
            error.name = "AbortError";
            reject(error);
          },
          { once: true },
        );
      });
    };

    const run = recoverLaunch({
      launchApi: "/api/modal-launches",
      launchId: "launch-modal-1",
      signal: controller.signal,
      fetch: fetch.fetchImpl,
      hostDirectFetch: host.hostDirectFetch,
      wait,
      callbacks,
    });
    await started;
    controller.abort();
    await expect(run).resolves.toBeUndefined();

    expect(fetch.calls).toHaveLength(1);
    expect(host.calls).toEqual([]);
    expect(seen.launched).toEqual([]);
    expect(seen.failures).toEqual([]);
    expect(seen.unavailable).toEqual([]);
    expect(seen.cleared).toBe(0);
  });

  it("waitForRetry clears its timer on abort and wakes early on visibility/online", async () => {
    vi.useFakeTimers();
    try {
      const controller = new AbortController();
      const aborted = waitForRetry(60_000, { signal: controller.signal });
      controller.abort();
      await expect(aborted).rejects.toMatchObject({ name: "AbortError" });
      expect(vi.getTimerCount()).toBe(0);

      let asyncCleanup = false;
      let wake: () => void = () => {};
      const woken = waitForRetry(60_000, {
        subscribeWake: (callback) => {
          wake = callback;
          return () => {
            asyncCleanup = true;
          };
        },
      });
      expect(vi.getTimerCount()).toBe(1);
      wake();
      await woken;
      expect(asyncCleanup).toBe(true);
      expect(vi.getTimerCount()).toBe(0);

      let syncCleanup = false;
      await waitForRetry(60_000, {
        subscribeWake: (callback) => {
          callback();
          return () => {
            syncCleanup = true;
          };
        },
      });
      expect(syncCleanup).toBe(true);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("decides queued and running records to follow and merges logs without duplicate lines", () => {
    const queued = decideLaunchRecord(
      { status: "queued", logs: ["queued"] },
      ["Initiating sandbox launch pipeline..."],
    );
    expect(queued).toEqual({
      kind: "follow",
      logs: ["Initiating sandbox launch pipeline...", "queued"],
      launchApi: null,
      seededLogCount: 1,
    });

    const running = decideLaunchRecord(
      {
        status: "running",
        logs: ["queued", "working"],
        launch_api: "/api/modal-launches",
      },
      ["Initiating sandbox launch pipeline...", "queued"],
    );
    expect(running).toEqual({
      kind: "follow",
      logs: ["Initiating sandbox launch pipeline...", "queued", "working"],
      launchApi: "/api/modal-launches",
      seededLogCount: 2,
    });

    expect(mergeLaunchLogs(["A", "A"], ["A", "A", "B"])).toEqual(["A", "A", "B"]);
    expect(mergeLaunchLogs([], ["only"])).toEqual(["only"]);
    expect(mergeLaunchLogs(["keep"], [])).toEqual(["keep"]);
  });

  it("recognizes the backend stream timeout as reconnectable while keeping real stream errors terminal", () => {
    expect(
      isStreamTimeoutError({ type: "error", detail: LAUNCH_STREAM_TIMEOUT_MESSAGE }),
    ).toBe(true);
    expect(isStreamTimeoutError({ type: "error", detail: "Invalid launch options" })).toBe(false);
    expect(isStreamTimeoutError({ type: "log", message: LAUNCH_STREAM_TIMEOUT_MESSAGE })).toBe(false);
  });

  it("tracks Modal fresh launches with their own saved key and launch API", async () => {
    const modal = await import("@/components/modals/fresh-sandbox-modal");
    expect(modal.ACTIVE_LAUNCH_KEYS.modal).toBe("factory.modal.active-launch");
    expect(modal.LAUNCH_APIS.modal).toBe("/api/modal-launches");
    expect(modal.trackedBackendName("modal")).toBe("modal");
    expect(modal.trackedBackendName("openshell")).toBe("openshell");
    expect(modal.trackedBackendName("docker")).toBe("docker");
    expect(modal.trackedBackendName("other")).toBeNull();
  });
});
