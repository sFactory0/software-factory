import {
  FactoryCommitStatusesSchema,
  FactoryCommitStatusViewSchema,
  type FactoryCommitSection,
  type FactoryCommitStatusView,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import { normalizeFactoryCommit } from "@/lib/factory-commit";
import type { Core } from "./types";

export const COMMIT_SECTIONS: readonly FactoryCommitSection[] = ["sandboxes", "snapshots"];

export function emptyCommitStatus(section: FactoryCommitSection): FactoryCommitStatusView {
  return {
    section,
    configured: true,
    available: false,
    repository: null,
    checked_at: null,
    attempted_at: null,
    error: null,
    main: null,
    revisions: {},
  };
}

export interface CommitStatus {
  /** Read saved status for both sections. Never contacts GitHub. */
  load(): Promise<void>;
  /** Compare one section's distinct creation commits with one Latest Main Commit. */
  refresh(section: FactoryCommitSection): Promise<void>;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** Saved per-section Factory commit status and its explicit refresh seam. */
export function createCommitStatus({ store }: Core): CommitStatus {
  const inFlight: Record<FactoryCommitSection, boolean> = { sandboxes: false, snapshots: false };
  let generation = 0;

  function revisionsFor(section: FactoryCommitSection): string[] {
    const state = store.snapshot();
    const raw = section === "sandboxes"
      ? state.sandboxes
          .filter((sandbox) => sandbox.running)
          .flatMap((sandbox) => [sandbox.software_factory_commit, sandbox.features?.software_factory_commit])
      : state.snapshots.map((snapshot) => snapshot.software_factory_commit);
    return Array.from(
      new Set(raw.map((value) => normalizeFactoryCommit(value)).filter((value): value is string => Boolean(value))),
    );
  }

  async function load() {
    const startedUnder = generation;
    try {
      const res = await fetch("/api/sandbox-commits", { cache: "no-store" });
      if (!res.ok) return;
      const parsed = FactoryCommitStatusesSchema.safeParse(await res.json());
      if (!parsed.success || startedUnder !== generation) return;
      store.set({
        factoryCommitStatus: {
          sandboxes: { ...parsed.data.sandboxes, section: "sandboxes" },
          snapshots: { ...parsed.data.snapshots, section: "snapshots" },
        },
      });
    } catch {
      // Reads are saved data only; a failed read leaves the unchecked state in place.
    }
  }

  async function refresh(section: FactoryCommitSection) {
    if (inFlight[section]) return;
    inFlight[section] = true;
    generation++;
    store.update((state) => ({
      ...state,
      factoryCommitRefreshing: { ...state.factoryCommitRefreshing, [section]: true },
    }));
    try {
      const res = await fetch("/api/sandbox-commits/refresh", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ section, revisions: revisionsFor(section) }),
      });
      if (!res.ok) throw new Error((await extractApiError(res, "Commit status refresh failed.")).message);
      const view = FactoryCommitStatusViewSchema.parse(await res.json());
      store.update((state) => ({
        ...state,
        factoryCommitStatus: {
          ...state.factoryCommitStatus,
          [section]: { ...view, section },
        },
        factoryCommitRefreshing: { ...state.factoryCommitRefreshing, [section]: false },
      }));
    } catch (err) {
      store.update((state) => ({
        ...state,
        factoryCommitStatus: {
          ...state.factoryCommitStatus,
          [section]: { ...state.factoryCommitStatus[section], error: message(err) },
        },
        factoryCommitRefreshing: { ...state.factoryCommitRefreshing, [section]: false },
      }));
    } finally {
      inFlight[section] = false;
    }
  }

  return { load, refresh };
}
