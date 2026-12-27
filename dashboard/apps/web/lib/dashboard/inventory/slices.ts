import { createStaleGuard, fetchSlice, type StaleGuard } from "./guard";
import type { Costs } from "./costs";
import type { Core, InventoryState, Slice, SandboxProfileStatus } from "./types";

export const SLICES: readonly Slice[] = ["apps", "sandboxes", "snapshots"];

/**
 * The rows of a sandbox listing. The bare row list is the default answer; with `profile=all` and
 * `include_profile_status`, the answer is `{sandboxes, profiles}` and the rows are its `sandboxes`.
 * Both shapes are read, so a response with or without the status key is accepted.
 */
function sandboxRows(body: unknown): unknown {
  if (body !== null && typeof body === "object" && !Array.isArray(body) && "sandboxes" in body) {
    return body.sandboxes;
  }
  return body;
}

function isProfileStatus(value: unknown): value is SandboxProfileStatus {
  return (
    typeof value === "object" &&
    value !== null &&
    "profile" in value &&
    "status" in value &&
    typeof value.profile === "string" &&
    typeof value.status === "string"
  );
}

/** The per-profile outcomes of a status-carrying response; a bare row list carries none. */
function profileStatuses(body: unknown): SandboxProfileStatus[] {
  if (body === null || typeof body !== "object" || Array.isArray(body) || !("profiles" in body)) return [];
  return Array.isArray(body.profiles) ? body.profiles.filter(isProfileStatus) : [];
}

/** Where each list lives, which query shape it takes, and whether its refresh also refreshes costs. */
const SPEC: Record<Slice, { path: string; query: "sandboxes" | "snapshots"; withCosts: boolean }> = {
  apps: { path: "/api/apps", query: "snapshots", withCosts: true },
  sandboxes: { path: "/api/sandboxes", query: "sandboxes", withCosts: false },
  snapshots: { path: "/api/snapshots", query: "snapshots", withCosts: false },
};

export interface Slices {
  guard: StaleGuard;
  /** The list URL for a profile (default: the selected one). */
  url(slice: Slice, profile?: string): string;
  profileOf(profile?: string): string;
  /** Fetch one list and apply it unless the guard moved on since `startedUnder`. */
  fetch(slice: Slice, url: string, startedUnder?: number): Promise<void>;
  /** Refresh one list (and costs, where today's behaviour does). Skipped while that list is in flight. */
  refresh(slice: Slice): Promise<void>;
}

export function createSlices({ store, deps }: Core, costs: Costs): Slices {
  const guard = createStaleGuard();
  const inFlight: Record<Slice, boolean> = { apps: false, sandboxes: false, snapshots: false };
  const flag = (slice: Slice) => `${slice}Refreshing` as keyof InventoryState;

  const profileOf = (profile?: string) => profile ?? deps.profile.current();

  function url(slice: Slice, profile?: string) {
    const selected = profileOf(profile);
    const profileParam = selected ? `profile=${encodeURIComponent(selected)}` : "";
    const { path, query } = SPEC[slice];
    if (query === "sandboxes") {
      // The server rejects the status key for a named profile, so it is asked only for the All Profiles listing.
      const statusParam = selected === "all" ? ["include_profile_status=true"] : [];
      return `${path}?${["all_apps=true", ...(profileParam ? [profileParam] : []), ...statusParam].join("&")}`;
    }
    return `${path}${profileParam ? `?${profileParam}` : ""}`;
  }

  const apply = (slice: Slice) => (data: unknown) => {
    if (slice !== "sandboxes") {
      store.set({ [slice]: data } as Partial<InventoryState>);
      return;
    }
    // A response without an array of rows is not a sandbox list: keep the list as it was.
    const rows = sandboxRows(data);
    if (Array.isArray(rows)) {
      store.set({ sandboxes: rows, sandboxProfiles: profileStatuses(data) } as Partial<InventoryState>);
    }
  };

  const fetchOne = (slice: Slice, listUrl: string, startedUnder?: number) =>
    fetchSlice(listUrl, apply(slice), guard, startedUnder);

  async function refresh(slice: Slice) {
    if (inFlight[slice]) return;
    inFlight[slice] = true;
    store.set({ [flag(slice)]: true } as Partial<InventoryState>);
    try {
      const selected = profileOf();
      await Promise.all([
        fetchOne(slice, url(slice, selected)),
        SPEC[slice].withCosts ? costs.fetch({ profile: selected, force: false }) : undefined,
      ]);
    } finally {
      inFlight[slice] = false;
      store.set({ [flag(slice)]: false } as Partial<InventoryState>);
    }
  }

  return { guard, url, profileOf, fetch: fetchOne, refresh };
}
