import type { LaunchStatusResponse } from "@dashboard/types";
import {
  createLaunchObserver,
  type LaunchObserver,
  type LaunchObserverDeps,
  type LaunchObserverRequestResult,
} from "@/lib/launch-observer";

async function fetchLaunchStatus(requestId: string, signal: AbortSignal): Promise<LaunchObserverRequestResult> {
  const res = await fetch(`/api/launches/${encodeURIComponent(requestId)}`, { signal, cache: "no-store" });
  return { ok: res.ok, status: res.status, json: () => res.json() as Promise<LaunchStatusResponse> };
}

/**
 * Follows Launch Requests by polling `/api/launches/{id}`. Each surface that follows one creates its
 * own follower, so separate launches never share progress.
 */
export function createLaunchFollower(deps: Omit<LaunchObserverDeps, "request">): LaunchObserver {
  return createLaunchObserver({ ...deps, request: fetchLaunchStatus });
}

/** POST the relaunch of an app; `resume` continues its thread. The caller decides what a failure means. */
export function requestRelaunch(appId: string, { resume = false }: { resume?: boolean } = {}): Promise<Response> {
  const suffix = resume ? "?resume=true" : "";
  return fetch(`/api/apps/${encodeURIComponent(appId)}/relaunch${suffix}`, { method: "POST" });
}
