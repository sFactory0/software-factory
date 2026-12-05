import { createStore, type Observable } from "./store";
import type { AutomationRun, AutomationTask } from "./automations";

export interface AutomationIssue {
  number: number;
  title: string;
  body: string;
  url: string;
  updated_at: string;
  labels: string[];
  fingerprint: string;
  blocked_by: Array<{ number: number; title: string; url: string; state: string }>;
  blocked_reason?: string | null;
  status: string;
  run_id: string | null;
  pr_url: string | null;
}

export interface AutomationTaskSettings {
  id: string;
  revision: number;
  name: string;
  repo: string;
  branch?: string | null;
  prompt: string;
  files: Record<string, string>;
  dockerfile: string;
  required_tools: Array<{ name: string; command: string[]; expected?: string }>;
  deadline_minutes: number;
  schedule_time?: string;
  grace_minutes?: number;
  models: Array<{ provider: string; sign_in_id: string; model: string; options: Record<string, unknown> }>;
  readiness?: { ready: boolean; detail: string };
}

export interface PendingInput {
  id: string;
  question_id?: string;
  question: string;
  state?: string;
  required?: boolean;
  header?: string;
  options?: Array<{ label: string; description?: string }>;
}

export interface AutomationRunDetail extends AutomationRun {
  pending_inputs?: PendingInput[];
  input_answers?: Array<Record<string, unknown>>;
  awaiting_input_since?: string | null;
  remaining_seconds?: number | null;
  continue_pending?: boolean;
}

export interface AutomationInboxState {
  repo: string;
  issues: AutomationIssue[];
  selectedNumber: number | null;
  fetched: boolean;
  nextCursor: string | null;
  fetchedAt: string | null;
  loading: boolean;
  loadingMore: boolean;
  error: string;
  settings: AutomationTaskSettings | null;
  settingsLoading: boolean;
  settingsError: string;
  settingsSaving: boolean;
  runs: AutomationRun[];
  runDetails: Record<string, AutomationRunDetail>;
  answerBusy: boolean;
}

export interface AutomationInboxDeps {
  request?: typeof fetch;
  runs?: Observable<{ runs: AutomationRun[]; tasks?: AutomationTask[] }>;
  now?: () => Date;
}

export interface AutomationInbox extends Observable<AutomationInboxState> {
  seedDefaultRepository(repo: string): void;
  selectRepository(repo: string): void;
  fetchIssues(): Promise<void>;
  loadMore(): Promise<void>;
  selectIssue(number: number | null): void;
  loadSettings(): Promise<void>;
  saveSettings(task: Record<string, unknown>): Promise<void>;
  checkSettings(): Promise<void>;
  runIssue(issue: AutomationIssue): Promise<"queued" | "review_required" | "blocked" | "existing" | "error">;
  inspectRun(runId: string): Promise<void>;
  answerRun(runId: string, requestId: string, answers: Record<string, string>): Promise<void>;
  cancelRun(runId: string): Promise<void>;
}

const activeStatuses = new Set(["queued", "preparing", "running", "checking", "publishing", "awaiting_input", "cancel_requested"]);
export const unresolvedBlockers = (issue: AutomationIssue) => issue.blocked_by.filter((blocker) => blocker.state.toLowerCase() !== "closed");
export const isBlockedIssue = (issue: AutomationIssue) => unresolvedBlockers(issue).length > 0 || ["blocked", "needs_verification"].includes(issue.status);
const message = (error: unknown) => error instanceof Error ? error.message : String(error);

export function createAutomationInbox(deps: AutomationInboxDeps = {}, initial: Partial<AutomationInboxState> = {}): AutomationInbox {
  const request: typeof fetch = deps.request ?? ((input, init) => fetch(input, init));
  const runsSource = deps.runs;
  const store = createStore<AutomationInboxState>({
    repo: "", issues: [], selectedNumber: null, fetched: false, nextCursor: null, fetchedAt: null,
    loading: false, loadingMore: false, error: "", settings: null, settingsLoading: false,
    settingsError: "", settingsSaving: false, runs: runsSource?.snapshot().runs ?? [], runDetails: {}, answerBusy: false, ...initial,
  });
  let generation = 0;
  let requestSequence = 0;
  let settingsSequence = 0;
  let defaultSeeded = false;
  const fetchedAt = deps.now ?? (() => new Date());

  async function json<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await request(url, { cache: "no-store", ...init });
    if (!response.ok) {
      const data = await response.json().catch(() => null) as { detail?: string; error?: string } | null;
      throw new Error(data?.detail ?? data?.error ?? `${response.status} ${response.statusText}`);
    }
    return response.json() as Promise<T>;
  }

  function seedDefaultRepository(repo: string) {
    if (!repo || defaultSeeded) return;
    defaultSeeded = true;
    if (!store.snapshot().repo) selectRepository(repo);
  }

  function selectRepository(repo: string) {
    if (repo === store.snapshot().repo) return;
    generation += 1;
    store.set({ repo, issues: [], selectedNumber: null, fetched: false, nextCursor: null, fetchedAt: null,
      loading: false, loadingMore: false, error: "", settings: null, settingsError: "" });
    store.set({ settingsLoading: false, settingsSaving: false });
    if (repo) void loadSettings();
  }

  async function fetchPage(cursor?: string, append = false) {
    const { repo } = store.snapshot();
    if (!repo || (append && !store.snapshot().nextCursor)) return;
    const ownGeneration = generation;
    const sequence = ++requestSequence;
    store.set(append ? { loadingMore: true, error: "" } : { loading: true, error: "" });
    try {
      const params = new URLSearchParams({ repo });
      if (cursor) params.set("cursor", cursor);
      const data = await json<{ repo: string; issues: AutomationIssue[]; next_cursor: string | null }>(`/api/automation-issues?${params}`);
      if (ownGeneration !== generation || sequence !== requestSequence) return;
      const current = store.snapshot();
      const issues = [...new Map((append ? [...current.issues, ...data.issues] : data.issues).map((issue) => [issue.number, issue])).values()];
      store.set({ issues, nextCursor: data.next_cursor, fetched: true, fetchedAt: fetchedAt().toISOString(),
        selectedNumber: append ? current.selectedNumber : null, error: "" });
    } catch (error) {
      if (ownGeneration === generation && sequence === requestSequence) store.set({ error: message(error) });
    } finally {
      if (ownGeneration === generation && sequence === requestSequence) store.set({ loading: false, loadingMore: false });
    }
  }

  async function loadSettings() {
    const { repo } = store.snapshot();
    if (!repo) return;
    const ownGeneration = generation;
    const sequence = ++settingsSequence;
    store.set({ settingsLoading: true, settingsError: "" });
    try {
      const data = await json<{ repo: string; task: AutomationTaskSettings | null }>(`/api/automation-repository-settings?repo=${encodeURIComponent(repo)}`);
      if (ownGeneration === generation && sequence === settingsSequence) store.set({ settings: data.task, settingsError: "" });
    } catch (error) {
      if (ownGeneration === generation && sequence === settingsSequence) store.set({ settingsError: message(error) });
    } finally {
      if (ownGeneration === generation && sequence === settingsSequence) store.set({ settingsLoading: false });
    }
  }

  async function inspectRun(runId: string) {
    try {
      const detail = await json<AutomationRunDetail>(`/api/automation-runs/${encodeURIComponent(runId)}`);
      store.set({ runDetails: { ...store.snapshot().runDetails, [runId]: detail },
        runs: [detail, ...store.snapshot().runs.filter((run) => run.id !== runId)] });
    } catch (error) {
      store.set({ error: message(error) });
    }
  }

  runsSource?.subscribe(() => {
    const source = runsSource.snapshot();
    store.set({ runs: source.runs });
    const settings = store.snapshot().settings;
    const refreshedTask = settings && (source.tasks ?? []).find((task) => task.id === settings.id);
    if (refreshedTask) store.set({ settings: refreshedTask as AutomationTaskSettings });
    const repo = store.snapshot().repo;
    const details = { ...store.snapshot().runDetails };
    for (const run of source.runs) {
      const issue = (run as AutomationRun & { issue?: { repo?: string; number?: number } }).issue;
      if (details[run.id] || (issue?.repo === repo && run.status === "awaiting_input")) {
        const rich = run as AutomationRunDetail;
        if (Array.isArray(rich.pending_inputs) || details[run.id]) details[run.id] = { ...details[run.id], ...rich };
        else void inspectRun(run.id);
      }
    }
    store.set({ runDetails: details });
  });
  if (runsSource) {
    for (const run of runsSource.snapshot().runs) {
      if (run.status === "awaiting_input") void inspectRun(run.id);
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    seedDefaultRepository,
    selectRepository,
    fetchIssues: () => fetchPage(),
    loadMore: () => fetchPage(store.snapshot().nextCursor ?? undefined, true),
    selectIssue: (selectedNumber) => store.set({ selectedNumber }),
    loadSettings,
    async saveSettings(task) {
      const { repo } = store.snapshot();
      if (!repo) return;
      const ownGeneration = generation;
      const sequence = ++settingsSequence;
      store.set({ settingsSaving: true, settingsError: "" });
      try {
        const taskCreate = { ...task } as Record<string, unknown>;
        delete taskCreate.id;
        delete taskCreate.revision;
        delete taskCreate.readiness;
        delete taskCreate.image_digest;
        delete taskCreate.enabled;
        delete taskCreate.created_at;
        delete taskCreate.updated_at;
        const saved = await json<{ repo: string; task: AutomationTaskSettings }>(`/api/automation-repository-settings?repo=${encodeURIComponent(repo)}`, {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...taskCreate, repo, name: String(task.name ?? `${repo} issue automation`) }),
        });
        if (ownGeneration === generation && sequence === settingsSequence) store.set({ settings: saved.task });
      } catch (error) { if (ownGeneration === generation && sequence === settingsSequence) store.set({ settingsError: message(error) }); }
      finally { if (ownGeneration === generation && sequence === settingsSequence) store.set({ settingsSaving: false }); }
    },
    async checkSettings() {
      const settings = store.snapshot().settings;
      if (!settings) return;
      const ownGeneration = generation;
      try {
        await json(`/api/automations/${encodeURIComponent(settings.id)}/check`, { method: "POST" });
        if (ownGeneration === generation) await loadSettings();
      } catch (error) { if (ownGeneration === generation) store.set({ settingsError: message(error) }); }
    },
    async runIssue(issue) {
      const { repo } = store.snapshot();
      const ownGeneration = generation;
      if (isBlockedIssue(issue)) return "blocked";
      if (activeStatuses.has(issue.status) && issue.run_id) return "existing";
      if (issue.pr_url || issue.status === "pr_open") return "existing";
      const settings = store.snapshot().settings;
      if (!settings || !settings.readiness?.ready) {
        store.set({ error: settings ? "Run settings need a successful runtime check. Open Repository settings and choose Check / Rebuild." : "No saved run settings exist for this repository. Open Repository settings to configure a Provider Sign-in and runtime." });
        return "error";
      }
      try {
        const result = await json<{ status: "queued" | "review_required" | "blocked" | "existing"; issue: AutomationIssue; run: AutomationRun | null; detail: string | null }>("/api/automation-issues/run", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ repo, number: issue.number, fingerprint: issue.fingerprint }),
        });
        const current = store.snapshot();
        if (ownGeneration !== generation) return result.status;
        const updatedIssue = {
          ...result.issue,
          ...((result.status === "blocked" || result.issue.status === "needs_verification") && result.detail ? { blocked_reason: result.detail } : {}),
          ...(result.status === "review_required" ? { status: "review_required" } : {}),
          ...(result.status === "blocked" ? { status: "blocked" } : {}),
          ...(result.run && (result.status === "queued" || result.status === "existing") ? {
            status: result.run.status, run_id: result.run.id, pr_url: result.run.pr_url ?? result.issue.pr_url,
          } : {}),
        };
        const runs = result.run ? [result.run, ...current.runs.filter((run) => run.id !== result.run!.id)] : current.runs;
        store.set({ issues: current.issues.map((item) => item.number === issue.number ? updatedIssue : item),
          selectedNumber: issue.number, runs, error: "" });
        return result.status;
      } catch (error) { if (ownGeneration === generation) store.set({ error: message(error) }); return "error"; }
    },
    inspectRun,
    async answerRun(runId, requestId, answers) {
      store.set({ answerBusy: true, error: "" });
      try {
        const run = await json<AutomationRunDetail>(`/api/automation-runs/${encodeURIComponent(runId)}/answer`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ request_id: requestId, answers }),
        });
        store.set({ runDetails: { ...store.snapshot().runDetails, [runId]: run },
          runs: [run, ...store.snapshot().runs.filter((item) => item.id !== runId)] });
      } catch (error) { store.set({ error: message(error) }); }
      finally { store.set({ answerBusy: false }); }
    },
    async cancelRun(runId) {
      try {
        const run = await json<AutomationRunDetail>(`/api/automation-runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
        store.set({ runDetails: { ...store.snapshot().runDetails, [runId]: run },
          runs: [run, ...store.snapshot().runs.filter((item) => item.id !== runId)] });
      } catch (error) { store.set({ error: message(error) }); }
    },
  };
}

export { activeStatuses };
