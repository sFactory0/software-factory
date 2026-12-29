import type {
  FactoryAppView,
  FactoryCommitSection,
  FactoryCommitStatusView,
  SandboxCost,
  SandboxSummary,
  SnapshotSummary,
} from "@dashboard/types";
import type { BrowserPort } from "../browser";
import type { Confirm, Notify } from "../feedback";
import type { Route } from "../route";
import type { Store } from "../store";

/** The three lists the Factory Backend serves per Modal Profile. */
export type Slice = "apps" | "sandboxes" | "snapshots";

/** One profile's outcome in the All Profiles sandbox listing: `ok`, or a failure with its message. */
export interface SandboxProfileStatus {
  profile: string;
  status: string;
  error: string | null;
  rows: number;
}

export interface InventoryState {
  /** Builder Workspaces (the API still calls them Factory Apps). Retired (ADR 0239): no reload or poll fetches them. */
  apps: FactoryAppView[];
  appsRefreshing: boolean;
  /** Development Sandboxes, with the Sandbox Features the Builder filters on. */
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
  /** Open a blank tab for a T3 handoff URL; see `BrowserPort.openTab`. */
  openTab: BrowserPort["openTab"];
}

/** What the internal files share. Not part of the module's interface. */
export interface Core {
  store: Store<InventoryState>;
  deps: InventoryDeps;
}
