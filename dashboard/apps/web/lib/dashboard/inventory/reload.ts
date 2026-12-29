import type { Costs } from "./costs";
import type { Slices } from "./slices";
import type { Core } from "./types";

/** Which lists a route waits for before a reload counts as done; every other route waits for both. */
function primarySlices(path: string) {
  if (path.startsWith("/sandboxes")) return ["sandboxes"] as const;
  if (path.startsWith("/snapshots")) return ["snapshots"] as const;
  return ["sandboxes", "snapshots"] as const;
}

export interface Reload {
  /**
   * Refresh the Sandboxes and Snapshots lists. A non-silent reload always runs and shows `loading`; a silent one is
   * skipped while another reload is in flight. Costs are fetched on non-silent reloads, profile
   * switches, and silent reloads only when the 60 s throttle has elapsed. Resolves when the
   * current route's lists have landed.
   */
  run(options: { silent: boolean; profile?: string }): Promise<void>;
}

export function createReload({ store, deps }: Core, slices: Slices, costs: Costs): Reload {
  let inFlight = false;

  async function run({ silent, profile }: { silent: boolean; profile?: string }) {
    if (silent && inFlight) return;
    const seq = slices.guard.advance();
    inFlight = true;
    if (!silent) store.set({ loading: true });
    const selected = slices.profileOf(profile);
    if (!silent || profile !== undefined || costs.isDue()) {
      void costs.fetch({ profile: selected, force: false });
    }

    // Builder Workspaces are not fetched here: the Builder is retired (ADR 0239) and nothing reads them.
    const fetches = new Map(
      (["sandboxes", "snapshots"] as const).map((slice) => [
        slice,
        slices.fetch(slice, slices.url(slice, selected), seq),
      ]),
    );
    const primary = Promise.all(primarySlices(deps.route.path() || "/").map((slice) => fetches.get(slice)));

    void Promise.allSettled(fetches.values()).finally(() => {
      if (seq === slices.guard.current()) inFlight = false;
    });

    try {
      await primary;
    } finally {
      if (!silent && seq === slices.guard.current()) store.set({ loading: false });
    }
  }

  return { run };
}
