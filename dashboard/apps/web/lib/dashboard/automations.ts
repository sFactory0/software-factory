import type { Notify } from "./feedback";
import type { Route } from "./route";
import { createStore, type Observable } from "./store";

export type AutomationProvider = "codex" | "claude" | "antigravity";
export type AutomationStatus = string;

export const AUTOMATION_PROVIDERS: readonly AutomationProvider[] = ["codex", "claude", "antigravity"];
export const PROVIDER_LABELS: Record<AutomationProvider, string> = {
  codex: "Codex",
  claude: "Claude",
  antigravity: "Antigravity",
};
export const OPTION_LABELS: Record<string, string> = {
  reasoningEffort: "Reasoning effort",
  effort: "Effort",
  thought_level: "Thought level",
};

export interface AutomationModelChoice {
  provider: AutomationProvider;
  model: string;
  label: string;
  option_key: "reasoningEffort" | "effort" | "thought_level";
  options: string[];
  default_option: string;
}

export const DEFAULT_AUTOMATION_MODELS: AutomationModelChoice[] = [
  { provider: "codex", model: "gpt-6.2-sol", label: "Codex · GPT-6.2 Sol", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "low" },
  { provider: "codex", model: "gpt-6.2-astra", label: "Codex · GPT-6.2 Astra", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "low" },
  { provider: "codex", model: "gpt-6.1-terra", label: "Codex · GPT-6.1 Terra", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "low" },
  { provider: "codex", model: "gpt-6.1-sol", label: "Codex · GPT-6.1 Sol", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "low" },
  { provider: "codex", model: "gpt-6-astra", label: "Codex · GPT-6 Astra", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "medium" },
  { provider: "codex", model: "gpt-6-luna", label: "Codex · GPT-6 Luna", option_key: "reasoningEffort", options: ["low", "medium", "high", "xhigh", "max"], default_option: "medium" },
  { provider: "claude", model: "claude-opus-5-5", label: "Claude · Opus 5.5", option_key: "effort", options: ["low", "medium", "high", "xhigh", "max", "ultrathink"], default_option: "medium" },
  { provider: "claude", model: "claude-sonnet-5-5", label: "Claude · Sonnet 5.5", option_key: "effort", options: ["low", "medium", "high", "xhigh", "max", "ultrathink"], default_option: "high" },
  { provider: "claude", model: "claude-fable-5-2", label: "Claude · Fable 5.2", option_key: "effort", options: ["low", "medium", "high", "xhigh", "max", "ultrathink"], default_option: "medium" },
  { provider: "claude", model: "claude-haiku-5-5", label: "Claude · Haiku 5.5", option_key: "effort", options: ["low", "medium", "high", "xhigh", "max", "ultrathink"], default_option: "medium" },
  { provider: "antigravity", model: "gemini-4-hydrogen", label: "Antigravity · Gemini 4 Hydrogen", option_key: "thought_level", options: ["low", "medium", "high", "xhigh"], default_option: "xhigh" },
  { provider: "antigravity", model: "gemini-3.8-flash", label: "Antigravity · Gemini 3.8 Flash", option_key: "thought_level", options: ["low", "medium", "high"], default_option: "high" },
  { provider: "antigravity", model: "claude-sonnet-4-6", label: "Antigravity · Claude Sonnet 4.6", option_key: "thought_level", options: ["low", "medium", "high", "xhigh"], default_option: "high" },
];

export interface AutomationSelection {
  provider: AutomationProvider;
  sign_in_id: string;
  model: string;
  options: Record<string, unknown>;
}

export interface AutomationTask {
  id: string;
  revision: number;
  name: string;
  repo: string;
  branch?: string | null;
  skill?: string;
  prompt: string;
  files: Record<string, string>;
  dockerfile: string;
  required_tools: Array<{ name: string; command: string[]; expected?: string }>;
  image_digest?: string | null;
  readiness?: { ready: boolean; detail: string; checks?: unknown[] };
  schedule_time: string;
  timezone: "Asia/Kolkata";
  grace_minutes: number;
  deadline_minutes: number;
  models: AutomationSelection[];
  issue_labels?: string[];
  enabled: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface AutomationAttempt {
  provider?: string;
  model?: string;
  status?: string;
  reason?: string;
  [key: string]: unknown;
}

export interface AutomationRun {
  id: string;
  task_id: string;
  task_revision: number;
  source: string;
  status: AutomationStatus;
  scheduled_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  deadline_at?: string | null;
  container_id?: string | null;
  workspace_path?: string | null;
  branch?: string | null;
  base_commit?: string | null;
  thread_id?: string | null;
  attempts?: AutomationAttempt[];
  logs?: string[];
  summary?: string | null;
  error?: string | null;
  pr_url?: string | null;
  resume_of?: string | null;
  issue?: { repo: string; number: number; title?: string } | null;
}

export interface AutomationSignIn {
  id: string;
  provider: AutomationProvider;
  name: string;
  ready: boolean;
  account?: string | null;
  busy?: boolean;
  detail?: string | null;
}

export interface RegistrationCredential {
  id: string;
  repositories: string[];
  revoked: boolean;
}

export interface IssuedRegistrationCredential {
  id: string;
  credential: string;
  repositories: string[];
}

export interface AutomationState {
  tasks: AutomationTask[];
  runs: AutomationRun[];
  nextRuns: Record<string, string | null>;
  models: AutomationModelChoice[];
  selectedRun: AutomationRun | null;
  signIns: AutomationSignIn[];
  credentials: RegistrationCredential[];
  issuedCredential: IssuedRegistrationCredential | null;
  credentialMessage: string;
  loading: boolean;
  busy: boolean;
  error: string;
  catalogError: string;
}

export interface AutomationDeps {
  route?: Pick<Route, "path" | "subscribe">;
  notify?: Notify;
  request?: typeof fetch;
  interval?: (fn: () => void, ms: number) => ReturnType<typeof setInterval>;
  clearInterval?: (handle: ReturnType<typeof setInterval>) => void;
}

export interface Automations extends Observable<AutomationState> {
  load(force?: boolean): Promise<void>;
  start(): () => void;
  create(task: Partial<AutomationTask>): Promise<AutomationTask | null>;
  save(id: string, task: Partial<AutomationTask>, expected_revision: number): Promise<AutomationTask | null>;
  saveDraft(
    editingId: string | null,
    draft: Partial<AutomationTask>,
    filesText: string,
    toolsText: string,
    labelsText: string,
    expectedRevision?: number,
  ): Promise<{ task: AutomationTask | null; error: string }>;
  check(id: string): Promise<void>;
  enable(id: string, enabled: boolean): Promise<void>;
  runNow(id: string): Promise<void>;
  cancel(runId: string): Promise<void>;
  resume(runId: string): Promise<void>;
  inspect(runId: string): Promise<void>;
  issueCredential(repositories: string[]): Promise<void>;
  revokeCredential(id: string): Promise<void>;
  clearError(): void;
}

const ACTIVE_ROUTE = "/automations";
const POLL_MS = 15000;
const emptyTask = (): Partial<AutomationTask> => ({
  name: "",
  repo: "",
  branch: "",
  skill: "",
  prompt: "",
  files: {},
  dockerfile: "",
  required_tools: [],
  schedule_time: "09:00",
  timezone: "Asia/Kolkata",
  grace_minutes: 30,
  deadline_minutes: 90,
  models: [],
  issue_labels: [],
  enabled: false,
});
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function automationDraft(task?: AutomationTask): Partial<AutomationTask> {
  return task ? structuredClone(task) : emptyTask();
}

export function defaultOptionForChoice(choice?: AutomationModelChoice): Record<string, unknown> {
  return choice?.default_option ? { [choice.option_key]: choice.default_option } : {};
}

export function switchAutomationProvider(
  provider: AutomationProvider,
  modelChoices: AutomationModelChoice[],
  signIns: AutomationSignIn[],
): Partial<AutomationSelection> {
  const model = modelChoices.find((m) => m.provider === provider);
  const available = signIns.filter((s) => s.provider === provider);
  const signIn = available.find((s) => s.ready) ?? available[0];
  return {
    provider,
    model: model?.model ?? "",
    sign_in_id: signIn?.id ?? "",
    options: defaultOptionForChoice(model),
  };
}

export function switchAutomationModel(
  provider: AutomationProvider,
  modelId: string,
  modelChoices: AutomationModelChoice[],
): Partial<AutomationSelection> {
  const choice = modelChoices.find((m) => m.provider === provider && m.model === modelId);
  return { model: modelId, options: defaultOptionForChoice(choice) };
}

export function setAutomationReasoningOption(
  selection: AutomationSelection,
  choice: AutomationModelChoice | undefined,
  value: string,
): Record<string, unknown> {
  if (!choice) return {};
  return value ? { [choice.option_key]: value } : {};
}

export function addAutomationModel(
  current: AutomationSelection[],
  modelChoices: AutomationModelChoice[],
  signIns: AutomationSignIn[],
): AutomationSelection[] {
  const chosenProvider =
    AUTOMATION_PROVIDERS.find((p) => signIns.some((s) => s.provider === p && s.ready) && modelChoices.some((m) => m.provider === p)) ??
    AUTOMATION_PROVIDERS.find((p) => signIns.some((s) => s.provider === p) && modelChoices.some((m) => m.provider === p));
  if (!chosenProvider) return current;
  const patch = switchAutomationProvider(chosenProvider, modelChoices, signIns);
  if (!patch.model || !patch.sign_in_id) return current;
  return [...current, {
    provider: chosenProvider,
    sign_in_id: patch.sign_in_id,
    model: patch.model,
    options: patch.options ?? {},
  }];
}

export function isTaskEnableable(task: AutomationTask | null, signIns: AutomationSignIn[]): boolean {
  if (!task || !task.readiness?.ready || !task.prompt.trim() || !task.models.length) return false;
  return task.models.every((m) => signIns.some((s) => s.id === m.sign_in_id && s.provider === m.provider && s.ready));
}

export function formatNextExecution(task: AutomationTask | null, nextRuns: Record<string, string | null>): string {
  if (!task) return "—";
  if (!task.enabled) return "Paused";
  const nextIso = nextRuns[task.id];
  if (!nextIso) return `${task.schedule_time} IST (daily)`;
  const parsed = new Date(nextIso);
  if (Number.isNaN(parsed.getTime())) return nextIso;
  try {
    return `${new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      dateStyle: "medium",
      timeStyle: "short",
    }).format(parsed)} IST`;
  } catch {
    return nextIso;
  }
}

export function parseTaskDraftPayload(
  draft: Partial<AutomationTask>,
  filesText: string,
  toolsText: string,
  labelsText: string,
): Partial<AutomationTask> {
  const files = JSON.parse(filesText) as unknown;
  const tools = JSON.parse(toolsText) as unknown;
  if (!files || Array.isArray(files) || typeof files !== "object" || !Array.isArray(tools)) {
    throw new Error("Files must be an object and required tools must be a list.");
  }
  return {
    ...draft,
    files: files as Record<string, string>,
    required_tools: tools as AutomationTask["required_tools"],
    issue_labels: labelsText.split(",").map((x) => x.trim()).filter(Boolean),
    timezone: "Asia/Kolkata",
    enabled: false,
  };
}

export function createAutomations(deps: AutomationDeps = {}, initial: Partial<AutomationState> = {}): Automations {
  const request: typeof fetch = deps.request ?? ((input, init) => fetch(input, init));
  const timer = deps.interval ?? setInterval;
  const clear = deps.clearInterval ?? clearInterval;
  const route = deps.route;
  const notify = deps.notify;
  const store = createStore<AutomationState>({
    tasks: [],
    runs: [],
    nextRuns: {},
    models: DEFAULT_AUTOMATION_MODELS,
    selectedRun: null,
    signIns: [],
    credentials: [],
    issuedCredential: null,
    credentialMessage: "",
    loading: false,
    busy: false,
    error: "",
    catalogError: "",
    ...initial,
  });

  let loading = false;
  let busy = false;
  let active = !route;
  let poll: ReturnType<typeof setInterval> | null = null;
  let controller: AbortController | null = null;
  let seq = 0;

  const onActiveRoute = () => {
    if (!route) return true;
    const path = route.path();
    return path === ACTIVE_ROUTE || path.startsWith(`${ACTIVE_ROUTE}/`);
  };

  async function json<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await request(url, { cache: "no-store", ...init });
    if (!response.ok) {
      const body = (await response.json().catch(() => null)) as { detail?: string; error?: string } | null;
      throw new Error(body?.detail ?? body?.error ?? `${response.status} ${response.statusText}`);
    }
    return response.json() as Promise<T>;
  }

  async function load(force = false) {
    if (route && !onActiveRoute()) return;
    if (!force && (loading || busy)) return;
    if (force) controller?.abort();
    const own = new AbortController();
    controller = own;
    loading = true;
    const id = ++seq;
    store.set({ loading: true });
    const [data, host, agy, creds] = await Promise.allSettled([
      json<{ tasks: AutomationTask[]; runs: AutomationRun[]; next_runs?: Record<string, string | null>; models?: AutomationModelChoice[] }>("/api/automations", { signal: own.signal }),
      json<{ sign_ins: Array<Omit<AutomationSignIn, "provider"> & { provider: "codex" | "claude" }> }>("/api/host-sign-ins", { signal: own.signal }),
      json<{ accounts: Array<{ id: string; name: string; signed_in: boolean; email?: string | null }> }>("/api/antigravity-admin", { signal: own.signal }),
      json<{ credentials?: RegistrationCredential[] }>("/api/automations/credentials", { signal: own.signal }),
    ]);
    if (id === seq && !own.signal.aborted && (!route || active)) {
      const next: Partial<AutomationState> = { loading: false };
      if (data.status === "fulfilled") {
        next.tasks = data.value.tasks ?? [];
        next.runs = data.value.runs ?? [];
        next.nextRuns = data.value.next_runs ?? {};
        if (Array.isArray(data.value.models) && data.value.models.length > 0) {
          next.models = data.value.models;
        }
        next.error = "";
        const selected = store.snapshot().selectedRun;
        if (selected) next.selectedRun = next.runs.find((run) => run.id === selected.id) ?? selected;
      } else {
        next.error = `Automations unavailable: ${msg(data.reason)}`;
      }
      const signIns: AutomationSignIn[] = [];
      if (host.status === "fulfilled") signIns.push(...(host.value.sign_ins ?? []));
      if (agy.status === "fulfilled") {
        signIns.push(...(agy.value.accounts ?? []).map((a) => ({
          id: a.id,
          name: a.name,
          provider: "antigravity" as const,
          ready: a.signed_in,
          account: a.email ?? null,
          busy: false,
        })));
      }
      next.signIns = signIns;
      if (creds.status === "fulfilled") {
        next.credentials = creds.value.credentials ?? [];
      }
      next.catalogError = [host, agy]
        .filter((x) => x.status === "rejected")
        .map((x) => msg((x as PromiseRejectedResult).reason))
        .join("; ");
      store.set(next);
    }
    if (id === seq) loading = false;
  }

  async function mutate(url: string, body?: unknown, method = "POST", toast?: string) {
    if (busy) return;
    busy = true;
    store.set({ busy: true, error: "" });
    try {
      await json(url, {
        method,
        headers: { "Content-Type": "application/json" },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      await load(true);
      if (toast) notify?.(toast, "success");
    } catch (e) {
      const message = msg(e);
      store.set({ error: message });
      notify?.(message, "error");
    } finally {
      busy = false;
      store.set({ busy: false });
    }
  }

  async function detail(id: string) {
    try {
      const selectedRun = await json<AutomationRun>(`/api/automation-runs/${encodeURIComponent(id)}`);
      store.set({ selectedRun });
    } catch (e) {
      const message = msg(e);
      store.set({ error: message });
      notify?.(message, "error");
    }
  }

  const stopPolling = () => {
    if (poll) clear(poll);
    poll = null;
  };

  function startPolling() {
    stopPolling();
    if (!active) return;
    poll = timer(() => void load(false), POLL_MS);
  }

  async function createTask(task: Partial<AutomationTask>) {
    busy = true;
    store.set({ busy: true, error: "" });
    try {
      const created = await json<AutomationTask>("/api/automations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(task),
      });
      await load(true);
      notify?.("Automation draft saved.", "success");
      return created;
    } catch (e) {
      const message = msg(e);
      store.set({ error: message });
      notify?.(message, "error");
      return null;
    } finally {
      busy = false;
      store.set({ busy: false });
    }
  }

  async function saveTask(id: string, task: Partial<AutomationTask>, expected_revision: number) {
    busy = true;
    store.set({ busy: true, error: "" });
    try {
      const saved = await json<AutomationTask>(`/api/automations/${encodeURIComponent(id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...task, expected_revision }),
      });
      await load(true);
      notify?.("Automation revision saved.", "success");
      return saved;
    } catch (e) {
      const message = msg(e);
      store.set({ error: message });
      notify?.(message, "error");
      return null;
    } finally {
      busy = false;
      store.set({ busy: false });
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    start() {
      const followRoute = () => {
        const now = onActiveRoute();
        if (now === active && (poll !== null || !now)) return;
        active = now;
        if (now) {
          void load(true);
          startPolling();
        } else {
          ++seq;
          controller?.abort();
          stopPolling();
        }
      };
      if (!route) {
        active = true;
        void load(true);
        startPolling();
        return () => {
          active = false;
          seq++;
          controller?.abort();
          stopPolling();
        };
      }
      const stopRoute = route.subscribe(followRoute);
      active = false;
      followRoute();
      return () => {
        stopRoute();
        active = false;
        seq++;
        controller?.abort();
        stopPolling();
      };
    },
    create: createTask,
    save: saveTask,
    async saveDraft(editingId, draft, filesText, toolsText, labelsText, expectedRevision) {
      let payload: Partial<AutomationTask>;
      try {
        payload = parseTaskDraftPayload(draft, filesText, toolsText, labelsText);
      } catch (e) {
        return { task: null, error: msg(e) };
      }
      const saved = editingId
        ? await saveTask(editingId, payload, expectedRevision ?? draft.revision ?? 1)
        : await createTask(payload);
      return { task: saved, error: "" };
    },
    check: (id) => mutate(`/api/automations/${encodeURIComponent(id)}/check`, undefined, "POST", "Runtime check queued."),
    enable: (id, enabled) => mutate(`/api/automations/${encodeURIComponent(id)}/enable`, { enabled }, "POST", enabled ? "Automation enabled." : "Automation paused."),
    runNow: (id) => mutate(`/api/automations/${encodeURIComponent(id)}/run`, undefined, "POST", "Automation run queued."),
    cancel: (runId) => mutate(`/api/automation-runs/${encodeURIComponent(runId)}/cancel`, undefined, "POST", "Run cancellation requested."),
    resume: (runId) => mutate(`/api/automation-runs/${encodeURIComponent(runId)}/resume`, undefined, "POST", "Run resume queued."),
    inspect: detail,
    async issueCredential(repositories) {
      if (busy) return;
      busy = true;
      store.set({ busy: true, credentialMessage: "", issuedCredential: null });
      try {
        const result = await json<IssuedRegistrationCredential>("/api/automations/credentials", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ repositories }),
        });
        store.set({ issuedCredential: result });
        await load(true);
        notify?.("Registration credential issued.", "success");
      } catch (e) {
        const message = msg(e);
        store.set({ credentialMessage: message });
        notify?.(message, "error");
      } finally {
        busy = false;
        store.set({ busy: false });
      }
    },
    async revokeCredential(id) {
      if (busy) return;
      busy = true;
      store.set({ busy: true, credentialMessage: "" });
      try {
        await json(`/api/automations/credentials/${encodeURIComponent(id)}`, { method: "DELETE" });
        const issued = store.snapshot().issuedCredential;
        store.set({
          ...(issued?.id === id ? { issuedCredential: null } : {}),
          credentialMessage: "Credential revoked.",
        });
        await load(true);
        notify?.("Credential revoked.", "success");
      } catch (e) {
        const message = msg(e);
        store.set({ credentialMessage: message });
        notify?.(message, "error");
      } finally {
        busy = false;
        store.set({ busy: false });
      }
    },
    clearError: () => store.set({ error: "" }),
  };
}
