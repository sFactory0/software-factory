import type { FactoryCommitSection } from "@dashboard/types";
import { createStore, type Observable } from "../store";
import { createCommitStatus, emptyCommitStatus } from "./commits";
import { createCosts } from "./costs";
import { createMutations, type Mutations } from "./mutations";
import { createPoll } from "./poll";
import { createReload } from "./reload";
import { createSlices } from "./slices";
import type { Core, InventoryDeps, InventoryState, Slice } from "./types";

export type { InventoryDeps, InventoryState, SandboxProfileStatus, Slice } from "./types";

/**
 * What exists in the factory for the selected Modal Profile: Builder Workspaces, Development
 * Sandboxes, Filesystem Snapshots and sandbox costs.
 *
 * Callers read the snapshot and ask for intent. Everything about *how* it stays fresh is behind
 * the interface: one guard that drops anything belonging to a previous profile, one in-flight
 * guard per list, the 60-second cost throttle, and the route-scoped 5-second poll.
 */
export interface Inventory extends Observable<InventoryState>, Mutations {
  /** Read saved Factory commit status for both sections. Never contacts GitHub. */
  loadFactoryCommitStatus(): Promise<void>;
  /** Refresh one list. Builder Workspaces also refresh costs. */
  refresh(slice: Slice): Promise<void>;
  /** Compare one section's distinct Factory creation commits with one Latest Main Commit. */
  refreshFactoryCommitStatus(section: FactoryCommitSection): Promise<void>;
  /** Force-refresh sandbox costs. */
  refreshCosts(): Promise<void>;
  /** Refresh everything, showing `loading` until the current route's lists land. */
  reload(): Promise<void>;
  /** Refresh everything without `loading`; skipped while another reload is running. */
  reloadSilently(): Promise<void>;
  setAutoRefresh(on: boolean): void;
  /** Reload when the operator selects another Modal Profile and run the poll. Returns a stop function. */
  start(): () => void;
}

export function createInventory(deps: InventoryDeps, initial: Partial<InventoryState> = {}): Inventory {
  const store = createStore<InventoryState>({
    apps: [],
    appsRefreshing: false,
    sandboxes: [],
    sandboxesRefreshing: false,
    sandboxProfiles: [],
    snapshots: [],
    snapshotsRefreshing: false,
    sandboxCosts: {},
    costsLoading: false,
    costsFetchedAt: null,
    loading: false,
    autoRefresh: false,
    ...initial,
    factoryCommitStatus: {
      sandboxes: { ...emptyCommitStatus("sandboxes"), ...initial.factoryCommitStatus?.sandboxes },
      snapshots: { ...emptyCommitStatus("snapshots"), ...initial.factoryCommitStatus?.snapshots },
    },
    factoryCommitRefreshing: { sandboxes: false, snapshots: false, ...initial.factoryCommitRefreshing },
  });
  const core: Core = { store, deps };
  const commitStatus = createCommitStatus(core);
  const costs = createCosts(core);
  const slices = createSlices(core, costs);
  const reload = createReload(core, slices, costs);
  const poll = createPoll(core, slices, costs);
  const mutations = createMutations(core, reload.run);
  let started = false;

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    ...mutations,
    loadFactoryCommitStatus: commitStatus.load,
    refresh: slices.refresh,
    refreshFactoryCommitStatus: commitStatus.refresh,
    refreshCosts: () => costs.fetch({ force: true }),
    reload: () => reload.run({ silent: false }),
    reloadSilently: () => reload.run({ silent: true }),
    setAutoRefresh(on) {
      store.set({ autoRefresh: on });
      if (started) poll.set(on);
    },
    start() {
      started = true;
      poll.set(store.snapshot().autoRefresh);
      const stopListening = deps.profile.onSelect((name) => {
        void reload.run({ silent: false, profile: name });
      });
      return () => {
        stopListening();
        poll.set(false);
        started = false;
      };
    },
  };
}
