import { AUTOMATION_TIMEZONE } from "@dashboard/types";
import type { EligibilitySignIn } from "@/lib/sign-ins/types";
import { parseTaskDraftPayload } from "./automation-draft";
import {
  AUTOMATION_PROVIDERS,
  type AutomationDeps,
  type AutomationModelChoice,
  type AutomationRun,
  type AutomationSignIn,
  type AutomationState,
  type AutomationTask,
  type IssuedRegistrationCredential,
  type RegistrationCredential,
  type Automations,
} from "./automation-types";
import { createStore } from "./store";

export * from "./automation-draft";
export * from "./automation-types";

const ACTIVE_ROUTE = "/automations";
const POLL_MS = 15000;
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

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
    timezone: AUTOMATION_TIMEZONE,
    models: [],
    modelsLoaded: false,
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
    // Every Sign-in is host-held, so each automation Provider's choices come from the one eligibility endpoint.
    const [data, creds, ...lists] = await Promise.allSettled([
      json<{ tasks: AutomationTask[]; runs: AutomationRun[]; next_runs?: Record<string, string | null>; timezone?: string; models?: AutomationModelChoice[] }>("/api/automations", { signal: own.signal }),
      json<{ credentials?: RegistrationCredential[] }>("/api/automations/credentials", { signal: own.signal }),
      ...AUTOMATION_PROVIDERS.map((provider) =>
        json<{ sign_ins: EligibilitySignIn[] }>(`/api/sign-ins/eligibility?${new URLSearchParams({ provider })}`, { signal: own.signal }),
      ),
    ]);
    if (id === seq && !own.signal.aborted && (!route || active)) {
      const next: Partial<AutomationState> = { loading: false };
      if (data.status === "fulfilled") {
        next.tasks = data.value.tasks ?? [];
        next.runs = data.value.runs ?? [];
        next.nextRuns = data.value.next_runs ?? {};
        if (typeof data.value.timezone === "string" && data.value.timezone.trim()) {
          next.timezone = data.value.timezone.trim();
        }
        next.models = Array.isArray(data.value.models) ? data.value.models : [];
        next.modelsLoaded = true;
        next.error = "";
        const selected = store.snapshot().selectedRun;
        if (selected) next.selectedRun = next.runs.find((run) => run.id === selected.id) ?? selected;
      } else {
        next.error = `Automations unavailable: ${msg(data.reason)}`;
      }
      const signIns: AutomationSignIn[] = [];
      const catalogErrors: string[] = [];
      lists.forEach((result, index) => {
        const provider = AUTOMATION_PROVIDERS[index];
        if (result.status === "fulfilled") signIns.push(...(result.value.sign_ins ?? []).map((entry) => ({ ...entry, provider })));
        else catalogErrors.push(msg(result.reason));
      });
      next.signIns = signIns;
      if (creds.status === "fulfilled") {
        next.credentials = creds.value.credentials ?? [];
      }
      next.catalogError = catalogErrors.join("; ");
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
    async saveDraft(editingId, draft, filesText, toolsText, labelsText, expectedRevision, checksText) {
      let payload: Partial<AutomationTask>;
      try {
        payload = parseTaskDraftPayload(draft, filesText, toolsText, labelsText, checksText, store.snapshot().timezone);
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
    restart: (runId) => mutate(`/api/automation-runs/${encodeURIComponent(runId)}/restart`, undefined, "POST", "Run restart queued."),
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
