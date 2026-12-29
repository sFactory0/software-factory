import type { Costs } from "./costs";
import type { Slices } from "./slices";
import type { Core } from "./types";

const POLL_INTERVAL_MS = 5000;

export interface Poll {
  /** Run the poll while `on` is true; replaces any running poll. */
  set(on: boolean): void;
}

/**
 * The route-scoped 5-second refresh. Sandboxes refreshes the sandbox list (and costs once the throttle allows), and
 * Snapshots refreshes snapshots. The landing route `/` redirects to Sandboxes, so it polls nothing (ADR 0239).
 * Overlap is prevented by each list's own in-flight guard.
 */
export function createPoll({ deps }: Core, slices: Slices, costs: Costs): Poll {
  let timer: ReturnType<typeof setInterval> | null = null;

  function tick() {
    const path = deps.route.path() || "/";
    if (path.startsWith("/sandboxes")) {
      void slices.refresh("sandboxes");
      if (costs.isDue()) void costs.fetch({ force: false });
    } else if (path.startsWith("/snapshots")) {
      void slices.refresh("snapshots");
    }
  }

  return {
    set(on) {
      if (timer) clearInterval(timer);
      timer = on ? setInterval(tick, POLL_INTERVAL_MS) : null;
    },
  };
}
