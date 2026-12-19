import type { LaunchResponse } from "@dashboard/types";
import { consumeSseStream, type LaunchStreamEvent } from "@/lib/format";
import { hostDirectFetch } from "@/lib/host-direct";
import { launchRefusal, type LaunchRefusal } from "@/lib/sign-ins/launch-accounts";

export const LAUNCH_RECONNECTING_MESSAGE = "⚠️ Connection lost. Reconnecting…";
export const LAUNCH_UNAVAILABLE_MESSAGE = "This launch is no longer available.";
export const LAUNCH_STREAM_TIMEOUT_MESSAGE =
  "The launch stream timed out. Reopen the launch to see its latest state.";
export const LAUNCH_RETRY_BACKOFF_MS = [1000, 2000, 4000, 5000] as const;

/** A tracked stream's own timeout closes only the stream, not the launch; reconcile instead of failing it. */
export function isStreamTimeoutError(event: LaunchStreamEvent): boolean {
  return event.type === "error" && event.detail === LAUNCH_STREAM_TIMEOUT_MESSAGE;
}

/** A tracked launch record as GET /api/{modal,sandbox,docker}-launches/{id} returns it. */
export interface LaunchRecord {
  launch_id?: string | null;
  status: string;
  phase?: string | null;
  label?: string | null;
  logs?: string[] | null;
  response?: LaunchResponse | null;
  error?: string | null;
  error_detail?: unknown;
  launch_api?: string | null;
  profile?: string | null;
  sandbox_id?: string | null;
  sandbox_name?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface LaunchRecoveryCallbacks {
  onStarted?: (started: { launchId: string; launchApi: string | null }) => void;
  onLogs?: (logs: string[]) => void;
  onReconnecting?: (reconnecting: boolean) => void;
  onClearAttempt?: () => void;
  onLaunched?: (response: LaunchResponse, logs: string[]) => void;
  onFailure?: (refusal: LaunchRefusal, logs: string[]) => void;
  onCancelled?: (
    kind: "cancelled" | "cleanup_pending",
    detail: string,
    logs: string[],
  ) => void;
  onUnavailable?: (message: string) => void;
}

export type LaunchFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
export type LaunchHostDirectFetch = (path: string, init?: RequestInit) => Promise<Response>;
export type LaunchConsumeSseStream = (
  response: Response,
  onEvent: (event: LaunchStreamEvent) => void,
) => Promise<void>;
export type LaunchWait = (ms: number, signal?: AbortSignal) => Promise<void>;

export interface RecoverLaunchOptions {
  launchApi: string;
  launchId: string;
  initialLogs?: readonly string[];
  signal?: AbortSignal;
  fetch?: LaunchFetch;
  hostDirectFetch?: LaunchHostDirectFetch;
  consumeSseStream?: LaunchConsumeSseStream;
  wait?: LaunchWait;
  backoffMs?: readonly number[];
  callbacks?: LaunchRecoveryCallbacks;
}

export type LaunchRecordDecision =
  | { kind: "ready"; response: LaunchResponse; logs: string[] }
  | { kind: "failed"; refusal: LaunchRefusal; logs: string[] }
  | { kind: "cancelled"; detail: string; logs: string[] }
  | { kind: "cleanup_pending"; detail: string; logs: string[] }
  | {
      kind: "follow";
      logs: string[];
      launchApi: string | null;
      seededLogCount: number;
    };

export function launchRecordLogs(record: { logs?: unknown }): string[] {
  if (!Array.isArray(record.logs)) return [];
  return record.logs.filter((line): line is string => typeof line === "string");
}

/**
 * Fold a record's persisted transcript into the lines already on screen. The record's log prefix is
 * authoritative, while a client-only preamble (or lines streamed before the record flushed) stays in front.
 */
export function mergeLaunchLogs(
  existing: readonly string[],
  recordLogs: readonly string[],
): string[] {
  const current = [...existing];
  const incoming = recordLogs.filter((line): line is string => typeof line === "string");
  if (incoming.length === 0) return current;
  if (current.length === 0) return [...incoming];
  const maxOverlap = Math.min(current.length, incoming.length);
  for (let overlap = maxOverlap; overlap > 0; overlap -= 1) {
    let matches = true;
    for (let index = 0; index < overlap; index += 1) {
      if (current[current.length - overlap + index] !== incoming[index]) {
        matches = false;
        break;
      }
    }
    if (matches) return [...current, ...incoming.slice(overlap)];
  }
  return [...current, ...incoming];
}

export function launchRefusalFromRecord(
  record: Pick<LaunchRecord, "error" | "error_detail">,
): LaunchRefusal {
  const fallback =
    typeof record.error === "string" && record.error.trim()
      ? record.error
      : "The launch failed.";
  if (record.error_detail !== undefined && record.error_detail !== null) {
    return launchRefusal(409, { detail: record.error_detail }, fallback);
  }
  return { kind: "message", message: fallback };
}

export function launchRefusalFromStreamError(
  detail: string | undefined,
  structured: unknown,
  fallback = "Fresh sandbox launch failed",
): LaunchRefusal {
  const message = typeof detail === "string" && detail.trim() ? detail : fallback;
  return launchRefusal(409, { detail: structured }, message);
}

export function decideLaunchRecord(
  record: LaunchRecord,
  currentLogs: readonly string[],
): LaunchRecordDecision {
  const recordLogs = launchRecordLogs(record);
  const logs = mergeLaunchLogs(currentLogs, recordLogs);
  if (record.status === "ready") {
    if (record.response) return { kind: "ready", response: record.response, logs };
    return {
      kind: "failed",
      refusal: { kind: "message", message: "The launch finished without a response." },
      logs,
    };
  }
  if (record.status === "failed") {
    return { kind: "failed", refusal: launchRefusalFromRecord(record), logs };
  }
  if (record.status === "cancelled") {
    return { kind: "cancelled", detail: record.error || "Launch cancelled.", logs };
  }
  if (record.status === "cleanup_pending") {
    return {
      kind: "cleanup_pending",
      detail: record.error || "Cancellation requested; cleanup is pending on the device.",
      logs,
    };
  }
  return {
    kind: "follow",
    logs,
    launchApi: record.launch_api ?? null,
    seededLogCount: recordLogs.length,
  };
}

function abortError(signal?: AbortSignal): Error {
  if (signal?.reason instanceof Error) return signal.reason;
  const error = new Error("The operation was aborted.");
  error.name = "AbortError";
  return error;
}

function isAbortError(error: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return (
    !!error &&
    typeof error === "object" &&
    "name" in error &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

/** Wait for a retry interval, waking up early on an operator-visible tab or restored connection. */
export function waitForRetry(
  ms: number,
  options: {
    signal?: AbortSignal;
    subscribeWake?: (wake: () => void) => () => void;
  } = {},
): Promise<void> {
  const { signal, subscribeWake } = options;
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortError(signal));
      return;
    }
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let unsubscribe: (() => void) | undefined;
    const cleanup = () => {
      if (timer !== undefined) clearTimeout(timer);
      timer = undefined;
      unsubscribe?.();
      unsubscribe = undefined;
      signal?.removeEventListener("abort", onAbort);
    };
    const finish = () => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve();
    };
    const onAbort = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(abortError(signal));
    };
    timer = setTimeout(finish, Math.max(0, ms));
    let stopWake: (() => void) | undefined;
    try {
      stopWake = subscribeWake?.(finish);
    } catch (error) {
      cleanup();
      reject(error);
      return;
    }
    if (settled) stopWake?.();
    else unsubscribe = stopWake;
    if (!settled) signal?.addEventListener("abort", onAbort, { once: true });
  });
}

function normalizeLaunchRecord(raw: unknown): LaunchRecord | null {
  if (!raw || typeof raw !== "object") return null;
  const value = raw as Record<string, unknown>;
  if (typeof value.status !== "string") return null;
  return {
    launch_id: typeof value.launch_id === "string" ? value.launch_id : null,
    status: value.status,
    logs: launchRecordLogs(value),
    response:
      value.response && typeof value.response === "object"
        ? (value.response as LaunchResponse)
        : null,
    error: typeof value.error === "string" ? value.error : null,
    error_detail: value.error_detail ?? null,
    launch_api: typeof value.launch_api === "string" ? value.launch_api : null,
  };
}

interface FollowOnceOptions {
  launchApi: string;
  launchId: string;
  logs: string[];
  skipLogCount: number;
  signal?: AbortSignal;
  hostDirectFetch: LaunchHostDirectFetch;
  consumeSseStream: LaunchConsumeSseStream;
  callbacks: LaunchRecoveryCallbacks;
}

interface FollowOnceResult {
  status: "terminal" | "retry" | "aborted";
  logs: string[];
  launchApi: string;
}

async function followLaunchOnce(options: FollowOnceOptions): Promise<FollowOnceResult> {
  const { launchId, signal, callbacks } = options;
  let { launchApi } = options;
  const logs = [...options.logs];
  if (signal?.aborted) return { status: "aborted", logs, launchApi };

  const streamController = new AbortController();
  const onParentAbort = () => streamController.abort();
  signal?.addEventListener("abort", onParentAbort, { once: true });
  let finished = false;
  let reconcile = false;
  let skip = options.skipLogCount;

  try {
    let response: Response;
    try {
      response = await options.hostDirectFetch(`${launchApi}/${launchId}/stream`, {
        signal: streamController.signal,
      });
    } catch (error) {
      if (finished) return { status: "terminal", logs, launchApi };
      if (reconcile) return { status: "retry", logs, launchApi };
      return {
        status: isAbortError(error, signal) ? "aborted" : "retry",
        logs,
        launchApi,
      };
    }
    if (signal?.aborted) return { status: "aborted", logs, launchApi };
    if (!response.ok) return { status: "retry", logs, launchApi };

    try {
      await options.consumeSseStream(response, (event) => {
        if (finished || reconcile || signal?.aborted) return;
        if (event.type === "started") {
          if (event.launch_api) launchApi = event.launch_api;
          callbacks.onStarted?.({
            launchId: event.launch_id,
            launchApi: event.launch_api ?? null,
          });
          return;
        }
        if (event.type === "log") {
          if (skip > 0) {
            skip -= 1;
            return;
          }
          logs.push(event.message);
          callbacks.onLogs?.([...logs]);
          return;
        }
        if (event.type === "done") {
          finished = true;
          callbacks.onClearAttempt?.();
          callbacks.onLaunched?.(event.response, [...logs]);
          streamController.abort();
          return;
        }
        if (event.type === "cancelled") {
          finished = true;
          callbacks.onClearAttempt?.();
          callbacks.onCancelled?.(
            "cancelled",
            event.detail || "Launch cancelled.",
            [...logs],
          );
          streamController.abort();
          return;
        }
        if (event.type === "cleanup_pending") {
          finished = true;
          callbacks.onClearAttempt?.();
          callbacks.onCancelled?.(
            "cleanup_pending",
            event.detail || "Cancellation requested; cleanup is pending on the device.",
            [...logs],
          );
          streamController.abort();
          return;
        }
        // A stream error can be a transient drop or timeout; confirm the record through GET.
        reconcile = true;
        streamController.abort();
      });
    } catch (error) {
      if (finished) return { status: "terminal", logs, launchApi };
      if (reconcile) return { status: "retry", logs, launchApi };
      return {
        status: isAbortError(error, signal) ? "aborted" : "retry",
        logs,
        launchApi,
      };
    }
    if (finished) return { status: "terminal", logs, launchApi };
    return { status: "retry", logs, launchApi };
  } finally {
    signal?.removeEventListener("abort", onParentAbort);
  }
}

/**
 * Follow an existing tracked launch without ever POSTing again: GET its durable record, honor a
 * terminal state, otherwise follow /stream. Transient network/5xx failures wait with bounded
 * backoff and wake on visibility/online (through the injected wait) until the attempt resolves.
 */
export async function recoverLaunch(options: RecoverLaunchOptions): Promise<void> {
  const { launchId, initialLogs = [], signal, callbacks = {} } = options;
  const fetchRecord: LaunchFetch =
    options.fetch ?? ((input, init) => globalThis.fetch(input, init));
  const fetchStream = options.hostDirectFetch ?? hostDirectFetch;
  const consumeStream = options.consumeSseStream ?? consumeSseStream;
  const wait =
    options.wait ?? ((ms, waitSignal) => waitForRetry(ms, { signal: waitSignal }));
  const backoffMs =
    options.backoffMs && options.backoffMs.length > 0
      ? options.backoffMs
      : LAUNCH_RETRY_BACKOFF_MS;
  let launchApi = options.launchApi;
  let logs = [...initialLogs];
  let failures = 0;
  let reconnecting: boolean | null = null;

  const publishReconnecting = (value: boolean) => {
    if (signal?.aborted || reconnecting === value) return;
    reconnecting = value;
    callbacks.onReconnecting?.(value);
  };

  const waitBeforeRetry = async (): Promise<boolean> => {
    if (signal?.aborted) return false;
    publishReconnecting(true);
    const delay = backoffMs[Math.min(failures, backoffMs.length - 1)];
    failures += 1;
    try {
      await wait(delay, signal);
    } catch {
      return false;
    }
    return !signal?.aborted;
  };

  while (!signal?.aborted) {
    let response: Response;
    try {
      response = await fetchRecord(`${launchApi}/${launchId}`, {
        cache: "no-store",
        signal,
      });
    } catch (error) {
      if (isAbortError(error, signal)) return;
      if (!(await waitBeforeRetry())) return;
      continue;
    }
    if (signal?.aborted) return;
    if (response.status === 404) {
      publishReconnecting(false);
      callbacks.onClearAttempt?.();
      callbacks.onUnavailable?.(LAUNCH_UNAVAILABLE_MESSAGE);
      return;
    }
    if (!response.ok) {
      if (!(await waitBeforeRetry())) return;
      continue;
    }

    let record: LaunchRecord | null = null;
    try {
      record = normalizeLaunchRecord(await response.json());
    } catch (error) {
      if (isAbortError(error, signal)) return;
    }
    if (signal?.aborted) return;
    if (!record) {
      if (!(await waitBeforeRetry())) return;
      continue;
    }

    publishReconnecting(false);
    const decision = decideLaunchRecord(record, logs);
    logs = decision.logs;
    if (signal?.aborted) return;
    callbacks.onLogs?.([...logs]);
    if (decision.kind === "ready") {
      callbacks.onClearAttempt?.();
      callbacks.onLaunched?.(decision.response, logs);
      return;
    }
    if (decision.kind === "failed") {
      callbacks.onClearAttempt?.();
      callbacks.onFailure?.(decision.refusal, logs);
      return;
    }
    if (decision.kind === "cancelled") {
      callbacks.onClearAttempt?.();
      callbacks.onCancelled?.("cancelled", decision.detail, logs);
      return;
    }
    if (decision.kind === "cleanup_pending") {
      callbacks.onClearAttempt?.();
      callbacks.onCancelled?.("cleanup_pending", decision.detail, logs);
      return;
    }
    if (decision.launchApi) launchApi = decision.launchApi;

    const followed = await followLaunchOnce({
      launchApi,
      launchId,
      logs,
      skipLogCount: decision.seededLogCount,
      signal,
      hostDirectFetch: fetchStream,
      consumeSseStream: consumeStream,
      callbacks,
    });
    logs = followed.logs;
    if (followed.launchApi) launchApi = followed.launchApi;
    if (followed.status === "terminal" || followed.status === "aborted") return;
    if (!(await waitBeforeRetry())) return;
  }
}
