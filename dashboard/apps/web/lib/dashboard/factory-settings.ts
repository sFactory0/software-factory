import {
  ApplyWritingModelResponseSchema,
  FactorySettingsViewSchema,
  type ApplyWritingModelResult,
  type FactorySettingsView,
  type RepositoryCatalogCache,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Notify } from "./feedback";
import { createStore, type Observable } from "./store";

export interface FactorySettingsState {
  /** Factory Settings (Writing Model, Default Repository, Work on Issues Template, Issue Improvement Prompt); null until first loaded. */
  settings: FactorySettingsView | null;
  /** The saved Repository Catalog. */
  catalog: RepositoryCatalogCache;
  refreshingRepositories: boolean;
}

export type SaveOutcome = { ok: true } | { ok: false; error: string };
export type ApplyOutcome =
  | { ok: true; results: ApplyWritingModelResult[] }
  | { ok: false; error: string };

/** The Builder's starting selection: the Default Repository and its branch. */
export interface RepositorySelection {
  repo: string;
  branch: string;
}

/**
 * Factory Settings and the Repository Catalog they point into. Owns saving settings, applying the
 * Writing Model to running sandboxes, refreshing the catalog, and the Default Repository
 * preselection rule (ADR 0115): the repository, on its catalog default branch (`main` until the
 * catalog knows it), or nothing when none is set.
 */
export interface FactorySettings extends Observable<FactorySettingsState> {
  /** Load saved settings and the cached catalog. Failures are logged and leave state untouched. Returns whether settings loaded. */
  load(): Promise<boolean>;
  refreshRepositories(): Promise<void>;
  /** Save, adopt the saved record and toast the result. Never throws; failures are an outcome. */
  save(input: SettingsInput): Promise<SaveOutcome>;
  /** Apply the saved Writing Model to running sandboxes and toast the tally. Never throws. */
  applyToRunning(): Promise<ApplyOutcome>;
  defaultSelection(): RepositorySelection | null;
}

/** Only supplied fields are saved; omitted fields retain their saved values. */
export interface SettingsInput {
  writingModel?: string;
  defaultRepository?: string;
  workOnIssuesTemplate?: string;
  issueImprovementPrompt?: string;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function createFactorySettings(
  { notify }: { notify: Notify },
  initial: Partial<FactorySettingsState> = {},
): FactorySettings {
  const store = createStore<FactorySettingsState>({
    settings: null,
    catalog: { org: null, refreshed_at: null, repos: [] },
    refreshingRepositories: false,
    ...initial,
  });

  async function load() {
    let loaded = false;
    await Promise.all([
      fetch("/api/github/repos", { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((data: RepositoryCatalogCache | null) => {
          if (data) store.set({ catalog: data });
        })
        .catch((e) => console.error("Failed loading cached GitHub repos:", e)),
      fetch("/api/settings", { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((data: FactorySettingsView | null) => {
          if (data) { store.set({ settings: data }); loaded = true; }
        })
        .catch((e) => console.error("Failed loading Factory Settings:", e)),
    ]);
    return loaded;
  }

  async function refreshRepositories() {
    if (store.snapshot().refreshingRepositories) return;
    store.set({ refreshingRepositories: true });
    try {
      const res = await fetch("/api/github/repos/refresh", { method: "POST", cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const catalog = (await res.json()) as RepositoryCatalogCache;
      store.set({ catalog });
      notify(`Loaded ${(catalog.repos || []).length} repositories.`);
    } catch (err) {
      notify(`Repo refresh failed: ${message(err)}`, "error");
    } finally {
      store.set({ refreshingRepositories: false });
    }
  }

  async function save({
    writingModel,
    defaultRepository,
    workOnIssuesTemplate,
    issueImprovementPrompt,
  }: SettingsInput): Promise<SaveOutcome> {
    try {
      const res = await fetch("/api/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(writingModel === undefined ? {} : { writing_model: writingModel }),
          ...(defaultRepository === undefined ? {} : { default_repository: defaultRepository || null }),
          ...(workOnIssuesTemplate === undefined ? {} : { work_on_issues_template: workOnIssuesTemplate }),
          ...(issueImprovementPrompt === undefined ? {} : { issue_improvement_prompt: issueImprovementPrompt }),
        }),
      });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const next = FactorySettingsViewSchema.parse(await res.json());
      store.set({ settings: next });
      const option = next.options.find((o) => o.id === next.writing_model);
      notify(
        option && !option.issues_ready
          ? `Saved. Scratchpad Issues cannot use ${option.label} yet: ${option.issues_detail}`
          : "Factory Settings saved.",
        option && !option.issues_ready ? "info" : "success",
      );
      return { ok: true };
    } catch (err) {
      const error = message(err);
      notify(`Saving Factory Settings failed: ${error}`, "error");
      return { ok: false, error };
    }
  }

  async function applyToRunning(): Promise<ApplyOutcome> {
    try {
      const res = await fetch("/api/settings/apply", { method: "POST" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const body = ApplyWritingModelResponseSchema.parse(await res.json());
      const applied = body.results.filter((r) => r.status === "applied").length;
      notify(`Writing Model applied to ${applied} of ${body.results.length} running sandbox(es).`);
      return { ok: true, results: body.results };
    } catch (err) {
      const error = message(err);
      notify(`Apply failed: ${error}`, "error");
      return { ok: false, error };
    }
  }

  function defaultSelection(): RepositorySelection | null {
    const { settings, catalog } = store.snapshot();
    const repo = settings?.default_repository?.trim();
    if (!repo) return null;
    const match = catalog.repos?.find((r) => r.full_name.toLowerCase() === repo.toLowerCase());
    return { repo, branch: match?.default_branch || "main" };
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    refreshRepositories,
    save,
    applyToRunning,
    defaultSelection,
  };
}
