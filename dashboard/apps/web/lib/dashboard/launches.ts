import type { LaunchStatusResponse, ModelChoice } from "@dashboard/types";
import {
  createLaunchObserver,
  type LaunchObserver,
  type LaunchObserverDeps,
  type LaunchObserverRequestResult,
} from "@/lib/launch-observer";
import { createStore, type Observable } from "./store";

/** The built-in model: shown until the catalog loads, and whenever it cannot be loaded. */
export const DEFAULT_MODEL: ModelChoice = {
  provider: "antigravity",
  model: "gemini-4-hydrogen",
  label: "Antigravity · Gemini 4 Hydrogen",
  is_default: true,
  thought_levels: [
    { id: "low", label: "Low" },
    { id: "medium", label: "Medium" },
    { id: "high", label: "High" },
    { id: "xhigh", label: "Extra" },
  ],
  default_thought_level: "xhigh",
};

export interface ModelCatalogState {
  models: ModelChoice[];
}

/**
 * The model picker's catalog from `/api/models`. The Builder and the Projects integration launcher
 * read the same list, so the dashboard loads it once and hands it to both.
 */
export interface ModelCatalog extends Observable<ModelCatalogState> {
  /**
   * Fetch the catalog and publish it. Resolves the models loaded, or null when the response holds
   * none usable (the built-in model stays). Rejects when the request itself fails.
   */
  load(): Promise<ModelChoice[] | null>;
}

export function createModelCatalog(): ModelCatalog {
  const store = createStore<ModelCatalogState>({ models: [DEFAULT_MODEL] });
  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    async load() {
      const res = await fetch("/api/models", { cache: "no-store" });
      const items: ModelChoice[] = res.ok ? await res.json() : [];
      if (!Array.isArray(items) || items.length === 0) return null;
      store.set({ models: items });
      return items;
    },
  };
}

async function fetchLaunchStatus(requestId: string, signal: AbortSignal): Promise<LaunchObserverRequestResult> {
  const res = await fetch(`/api/launches/${encodeURIComponent(requestId)}`, { signal, cache: "no-store" });
  return { ok: res.ok, status: res.status, json: () => res.json() as Promise<LaunchStatusResponse> };
}

/**
 * Follows Launch Requests by polling `/api/launches/{id}`. Each surface that follows one creates its
 * own follower, so a Builder launch and an integration launch never share progress.
 */
export function createLaunchFollower(deps: Omit<LaunchObserverDeps, "request">): LaunchObserver {
  return createLaunchObserver({ ...deps, request: fetchLaunchStatus });
}

/** POST the relaunch of an app; `resume` continues its thread. The caller decides what a failure means. */
export function requestRelaunch(appId: string, { resume = false }: { resume?: boolean } = {}): Promise<Response> {
  const suffix = resume ? "?resume=true" : "";
  return fetch(`/api/apps/${encodeURIComponent(appId)}/relaunch${suffix}`, { method: "POST" });
}
