import { OpenIssuePageSchema, type OpenIssue, type OpenIssuePage } from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import { issueWorkspaceName, renderWorkOnIssuesPrompt } from "@/lib/work-on-issues";
import type { Builder } from "./builder";
import type { FactorySettings } from "./factory-settings";
import type { Notify } from "./feedback";
import { createStore, type Observable } from "./store";

export interface OpenIssuesState {
  /** The repository whose open issues are listed; "" when none is chosen. */
  repo: string;
  /** Loaded issues, newest activity first, five more per Load more. */
  issues: OpenIssue[];
  /** Continues the list; null on the last page. */
  nextCursor: string | null;
  loading: boolean;
  /** At least one page has arrived for `repo`. */
  loaded: boolean;
  /** Whether that page came from a saved snapshot; a cache miss never calls GitHub. */
  available: boolean;
  /** The saved page's last successful refresh, if it has one. */
  refreshedAt: string | null;
  error: string;
  /** Selected issues, in list order; kept across Load more and Refresh, cleared with the repository. */
  selected: OpenIssue[];
}

/** One page of a repository's open issues; `cursor` continues a previous page. */
export type OpenIssuesRequest = (repo: string, cursor: string | null) => Promise<OpenIssuePage>;

export const openIssuesRequest: OpenIssuesRequest = async (repo, cursor) => {
  const params = new URLSearchParams({ repo });
  if (cursor) params.set("cursor", cursor);
  const res = await fetch(`/api/scratchpad/issues/open/cached?${params}`, { cache: "no-store" });
  if (!res.ok) throw new Error((await extractApiError(res)).message);
  return OpenIssuePageSchema.parse(await res.json());
};

/** Explicit Refresh: fetch one page from GitHub and save it for later reads. */
export const openIssuesRefresh: OpenIssuesRequest = async (repo, cursor) => {
  const params = new URLSearchParams({ repo });
  if (cursor) params.set("cursor", cursor);
  const res = await fetch(`/api/scratchpad/issues/open/refresh?${params}`, { method: "POST", cache: "no-store" });
  if (!res.ok) throw new Error((await extractApiError(res)).message);
  return OpenIssuePageSchema.parse(await res.json());
};

export interface OpenIssuesDeps {
  request?: OpenIssuesRequest;
  refreshRequest?: OpenIssuesRequest;
  builder: Pick<Builder, "loadIssueWork">;
  settings: Pick<FactorySettings, "snapshot">;
  notify: Notify;
}

/**
 * The Scratchpad's open-issues view of a repository (ADR 0123), the saved page it reads, and the
 * operator's selection of those issues. The list is a durable snapshot refreshed only by an explicit
 * Refresh; loading it reads the saved page and never contacts GitHub. Handing the selection to the
 * Builder only fills its draft, which the operator reviews and launches there.
 */
export interface OpenIssues extends Observable<OpenIssuesState> {
  /** List this repository from its first page; a different repository clears the selection. */
  show(repo: string): Promise<void>;
  /** Reload the first page, keeping the selection. */
  refresh(): Promise<void>;
  loadMore(): Promise<void>;
  toggle(issue: OpenIssue): void;
  clearSelection(): void;
  /**
   * Fill the Builder draft from the Work on Issues Template. Resolves true when the draft was
   * filled (the caller then opens the Builder) and false when nothing changed.
   */
  openInBuilder(): Promise<boolean>;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** The selection in list order; issues no longer loaded keep their place at the end. */
function inListOrder(issues: OpenIssue[], selected: OpenIssue[]): OpenIssue[] {
  const picked = new Set(selected.map((issue) => issue.number));
  const listed = issues.filter((issue) => picked.has(issue.number));
  const shown = new Set(listed.map((issue) => issue.number));
  return [...listed, ...selected.filter((issue) => !shown.has(issue.number))];
}

export function createOpenIssues(deps: OpenIssuesDeps, initial: Partial<OpenIssuesState> = {}): OpenIssues {
  const request = deps.request ?? openIssuesRequest;
  const refreshRequest = deps.refreshRequest ?? deps.request ?? openIssuesRefresh;
  const store = createStore<OpenIssuesState>({
    repo: "",
    issues: [],
    nextCursor: null,
    loading: false,
    loaded: false,
    available: true,
    refreshedAt: null,
    error: "",
    selected: [],
    ...initial,
  });
  // Only the newest request may publish, so a slow page for an old repository is dropped.
  let sequence = 0;

  async function fetchPage(cursor: string | null, { live }: { live: boolean }) {
    const { repo } = store.snapshot();
    if (!repo) return;
    const ticket = ++sequence;
    store.set({ loading: true, error: "" });
    try {
      const page = await (live ? refreshRequest : request)(repo, cursor);
      if (ticket !== sequence) return;
      store.update((s) => {
        const base = cursor ? s.issues : [];
        const known = new Set(base.map((issue) => issue.number));
        const issues = [...base, ...page.issues.filter((issue) => !known.has(issue.number))];
        return { ...s, issues, nextCursor: page.next_cursor, loaded: true, loading: false,
          available: page.available ?? true,
          refreshedAt: page.refreshed_at ?? s.refreshedAt,
          error: page.error || s.error,
          selected: inListOrder(issues, s.selected) };
      });
    } catch (err) {
      if (ticket !== sequence) return;
      store.set({ loading: false, error: message(err) });
    }
  }

  async function show(repo: string) {
    const clean = repo.trim();
    const current = store.snapshot();
    if (clean === current.repo && (current.loaded || current.loading)) return;
    sequence++;
    store.set({ repo: clean, issues: [], nextCursor: null, loaded: false, loading: false,
      available: true, refreshedAt: null, error: "", selected: [] });
    await fetchPage(null, { live: false });
  }

  async function openInBuilder() {
    const { repo, selected } = store.snapshot();
    if (!repo || selected.length === 0) return false;
    const { settings, catalog } = deps.settings.snapshot();
    const template = settings?.work_on_issues_template || settings?.work_on_issues_default;
    if (!template) {
      deps.notify("Factory Settings are still loading. Try again in a moment.", "error");
      return false;
    }
    const match = catalog.repos.find((r) => r.full_name.toLowerCase() === repo.toLowerCase());
    const accepted = await deps.builder.loadIssueWork({
      repo,
      branch: match?.default_branch || "main",
      prompt: renderWorkOnIssuesPrompt(template, selected),
      name: issueWorkspaceName(selected.map((issue) => issue.number)),
    });
    if (!accepted) return false;
    store.set({ selected: [] });
    deps.notify(`Loaded ${selected.length} issue(s) into the Builder. Review the prompt and sandbox, then launch.`);
    return true;
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    show,
    refresh: () => fetchPage(null, { live: true }),
    async loadMore() {
      const { nextCursor, loading } = store.snapshot();
      if (nextCursor && !loading) await fetchPage(nextCursor, { live: true });
    },
    toggle(issue) {
      store.update((s) => {
        const on = s.selected.some((picked) => picked.number === issue.number);
        const selected = on ? s.selected.filter((picked) => picked.number !== issue.number) : [...s.selected, issue];
        return { ...s, selected: inListOrder(s.issues, selected) };
      });
    },
    clearSelection: () => store.set({ selected: [] }),
    openInBuilder,
  };
}
