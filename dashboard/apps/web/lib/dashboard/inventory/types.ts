import type {
  FactoryCommitSection,
  FactoryCommitStatusView,
  SandboxCost,
  SandboxSummary,
  SnapshotSummary,
} from "@dashboard/types";
import type { Confirm, Notify } from "../feedback";
import type { Route } from "../route";
import type { Store } from "../store";

/** The two lists the dashboard refreshes per Modal Profile. */
export type Slice = "sandboxes" | "snapshots";

/** One profile's outcome in the All Profiles sandbox listing: `ok`, or a failure with its message. */
export interface SandboxProfileStatus {
  profile: string;
  status: string;
  error: string | null;
  rows: number;
}

export interface InventoryState {
  /** Development Sandboxes, with their Sandbox Features. */
  sandboxes: SandboxSummary[];
  sandboxesRefreshing: boolean;
  /** Each profile's listing outcome, from the All Profiles listing only; empty for a named profile. */
  sandboxProfiles: SandboxProfileStatus[];
  /** Filesystem Snapshots. */
  snapshots: SnapshotSummary[];
  snapshotsRefreshing: boolean;
  /** Saved Factory commit comparisons for the Sandboxes and Snapshots sections. */
  factoryCommitStatus: Record<FactoryCommitSection, FactoryCommitStatusView>;
  factoryCommitRefreshing: Record<FactoryCommitSection, boolean>;
  sandboxCosts: Record<string, SandboxCost>;
  costsLoading: boolean;
  costsFetchedAt: string | null;
  /** A full reload is running and the current route's lists have not landed yet. */
  loading: boolean;
  /** The 5-second, route-scoped refresh is on. */
  autoRefresh: boolean;
}

/** What Inventory needs from the rest of the dashboard. Each is a seam with a real adapter and a fake. */
export interface InventoryDeps {
  /** The selected Modal Profile; `onSelect` fires when the operator switches. */
  profile: { current(): string; onSelect(listener: (name: string) => void): () => void };
  route: Pick<Route, "path">;
  notify: Notify;
  confirm: Confirm;
}

/** What the internal files share. Not part of the module's interface. */
export interface Core {
  store: Store<InventoryState>;
  deps: InventoryDeps;
}
