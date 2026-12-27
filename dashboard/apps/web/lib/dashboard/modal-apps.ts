import {
  ModalAppsStopResponseSchema,
  ModalAppsViewSchema,
  type ModalAppStopResult,
  type ModalAppsGroup,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Confirm, Notify } from "./feedback";
import { createStore, type Observable } from "./store";

export const MODAL_APPS_API = "/api/modal-apps";

const LOAD_FAILED = "Modal Apps could not be loaded from the Factory Backend.";
const REFRESH_FAILED = "The refresh request failed.";
const STOP_FAILED = "The stop request failed.";

export interface ModalAppsState {
  groups: ModalAppsGroup[];
  /** `idle` before the first saved read, `ready` once the backend answered, `unavailable` when it did not. */
  status: "idle" | "ready" | "unavailable";
  refreshing: boolean;
  /** The Profile whose Stop request is in flight, or null. */
  stopping: string | null;
}

export type ModalAppsOutcome = { ok: true } | { ok: false; error: string };
export type ModalAppsStopOutcome =
  | { ok: true; results: ModalAppStopResult[] }
  | { ok: false; error: string };

export interface ModalApps extends Observable<ModalAppsState> {
  /** Read the saved live-App snapshots. Never contacts Modal. */
  load(): Promise<void>;
  /** Explicitly list every configured Profile's live Apps once. */
  refresh(): Promise<ModalAppsOutcome>;
  /** Ask first, then stop selected Apps in one Profile and adopt the updated saved view. */
  stop(profile: string, appIds: readonly string[]): Promise<ModalAppsStopOutcome>;
}

export interface ModalAppsDeps {
  notify: Notify;
  confirm: Confirm;
}

const message = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);
const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

async function readView(res: Response, fallback: string) {
  if (!res.ok) throw new Error((await extractApiError(res, fallback)).message);
  try {
    return ModalAppsViewSchema.parse(await res.json());
  } catch {
    throw new Error(fallback);
  }
}

async function readStopResponse(res: Response, fallback: string) {
  if (!res.ok) throw new Error((await extractApiError(res, fallback)).message);
  try {
    return ModalAppsStopResponseSchema.parse(await res.json());
  } catch {
    throw new Error(fallback);
  }
}

function selectedResources(apps: ModalAppsGroup["apps"], appIds: readonly string[]) {
  const wanted = new Set(appIds);
  return apps.filter((app) => wanted.has(app.app_id));
}

function stopConfirmation(profile: string, apps: ModalAppsGroup["apps"], appIds: readonly string[], confirm: Confirm) {
  const selected = selectedResources(apps, appIds);
  const names = selected.map((app) => app.name || app.app_id);
  const count = appIds.length;
  const list = names.length ? names.map((name) => `“${name}”`).join(", ") : `${count} selected App${count === 1 ? "" : "s"}`;
  const plural = count === 1 ? "" : "s";
  const functions = selected.reduce((total, app) => total + app.functions_count, 0);
  const servers = selected.reduce((total, app) => total + app.servers_count, 0);
    const resourceWarning = functions > 0 || servers > 0
    ? ` Selected Apps include Functions (${functions}) and Servers (${servers}); stopping the App${plural} stops them too.`
    : "";
  const subject = count === 1 ? "the App" : "the selected Apps";
  return confirm({
    title: count === 1 ? `Stop Modal App ${list}?` : `Stop ${count} Modal Apps in “${profile}”?`,
    message:
      `This stops ${list} in Modal Profile “${profile}”. All running containers and sandboxes in ${subject} ` +
      `are terminated immediately and cannot be restored.${resourceWarning}`,
    confirmLabel: count === 1 ? "Stop App" : `Stop selected (${count})`,
    destructive: true,
  });
}

/**
 * Modal Apps of Connections (ADR 0199 / ADR 0200). Loading reads saved snapshots only; Refresh and Stop are
 * explicit operator actions recorded by the backend. There is no polling, timer, or automatic refresh.
 */
export function createModalApps(
  { notify, confirm }: ModalAppsDeps,
  initial: Partial<ModalAppsState> = {},
): ModalApps {
  const store = createStore<ModalAppsState>({
    groups: [],
    status: "idle",
    refreshing: false,
    stopping: null,
    ...initial,
  });

  async function load() {
    try {
      const res = await fetch(MODAL_APPS_API, { cache: "no-store" });
      const view = await readView(res, LOAD_FAILED);
      store.set({ groups: view.groups, status: "ready" });
    } catch (err) {
      console.error("Failed loading Modal Apps:", err);
      store.set({ status: "unavailable" });
    }
  }

  async function refresh(): Promise<ModalAppsOutcome> {
    if (store.snapshot().refreshing) return { ok: false, error: "A refresh is already in progress." };
    store.set({ refreshing: true });
    try {
      const res = await fetch(`${MODAL_APPS_API}/refresh`, { method: "POST", cache: "no-store" });
      const view = await readView(res, REFRESH_FAILED);
      store.set({ groups: view.groups, status: "ready" });
      const failed = view.groups.filter((group) => group.error).length;
      notify(
        failed ? `Modal Apps refreshed; ${failed} Profile${failed === 1 ? "" : "s"} could not be refreshed.` : "Modal Apps refreshed.",
        failed ? "error" : "success",
      );
      return { ok: true };
    } catch (err) {
      const error = message(err, REFRESH_FAILED);
      notify(`Refreshing Modal Apps failed: ${error}`, "error");
      return { ok: false, error };
    } finally {
      store.set({ refreshing: false });
    }
  }

  async function stop(profile: string, appIds: readonly string[]): Promise<ModalAppsStopOutcome> {
    const deduped = [...new Set(appIds)];
    if (!profile || deduped.length === 0) return { ok: false, error: "Select at least one App to stop." };
    const group = store.snapshot().groups.find((item) => item.profile === profile);
    const accepted = await stopConfirmation(profile, group?.apps ?? [], deduped, confirm);
    if (!accepted) return { ok: false, error: "Cancelled." };
    store.set({ stopping: profile });
    try {
      const res = await fetch(`${MODAL_APPS_API}/stop`, {
        method: "POST",
        cache: "no-store",
        ...json({ profile, app_ids: deduped }),
      });
      const response = await readStopResponse(res, STOP_FAILED);
      store.set({ groups: response.groups, status: "ready" });
      const succeeded = response.results.filter((result) => result.ok).length;
      const failed = response.results.length - succeeded;
      if (failed === 0) {
        notify(`Stopped ${succeeded} Modal App${succeeded === 1 ? "" : "s"} in “${profile}”.`, "success");
      } else {
        notify(
          `Stopped ${succeeded} of ${response.results.length} Modal App${response.results.length === 1 ? "" : "s"} ` +
            `in “${profile}”; failures remain listed.`,
          "error",
        );
      }
      return { ok: true, results: response.results };
    } catch (err) {
      const error = message(err, STOP_FAILED);
      notify(`Stopping the selected Modal Apps failed: ${error}`, "error");
      return { ok: false, error };
    } finally {
      store.set({ stopping: null });
    }
  }

  return { snapshot: store.snapshot, subscribe: store.subscribe, load, refresh, stop };
}
