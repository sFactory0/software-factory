import type { LaunchStatusResponse, ModelChoice, SandboxSummary } from "@dashboard/types";
import { createLaunchObserver, type LaunchObserver } from "@/lib/launch-observer";
import { extractApiError } from "@/lib/format";
import type { BrowserPort } from "../browser";
import type { Confirm, Notify } from "../feedback";
import type { RepositorySelection } from "../factory-settings";
import type { Inventory } from "../inventory";
import { createStore, type Observable } from "../store";
import { DEFAULT_MODEL, draftRules, initialDraft, type BuilderDraftState } from "./draft";
import { canLaunch, launchRequestBody } from "./launch-request";
import { eligibleSandboxes, requirementsFor, resolveChoice, type SandboxChoice } from "./sandbox-choice";

export type { BuilderDraftState } from "./draft";
export type { SandboxChoice } from "./sandbox-choice";

export interface BuilderState {
  draft: BuilderDraftState;
  models: ModelChoice[];
  /** A launch request is being sent. */
  submitting: boolean;
  /** The Launch Request being followed, if any. */
  activeLaunch: LaunchStatusResponse | null;
  /** The operator's pick of hosting sandbox; `auto` follows the default. */
  sandboxChoice: SandboxChoice;
}

export interface BuilderDeps {
  inventory: Pick<Inventory, "reloadSilently" | "snapshot">;
  profile: { current(): string };
  /** Where a new draft starts (ADR 0115). */
  defaultRepository: { defaultSelection(): RepositorySelection | null };
  notify: Notify;
  /** Asks before an Issue Work handoff replaces a prompt the operator typed. */
  confirm: Confirm;
  browser: Pick<BrowserPort, "setLaunchId">;
}

/** What the Scratchpad hands the Builder for the selected issues (ADR 0123). */
export interface IssueWork {
  repo: string;
  branch: string;
  prompt: string;
  name: string;
}

/**
 * The Builder: the draft of the Builder Workspace being created, the models it can use, and the
 * Launch Requests it starts and follows. The form changes the draft only through these methods,
 * so which switches imply which (repository vs new app, VM vs XFCE, model vs thinking level)
 * lives here and nowhere else.
 */
export interface Builder extends Observable<BuilderState> {
  /** Set independent fields. Coupled fields have their own methods below. */
  update(patch: Partial<BuilderDraftState>): void;
  /** Select this repository, or return to new-app mode if it is already selected. */
  toggleRepository(repo: { full_name: string; default_branch?: string | null }): void;
  clearRepository(): void;
  /** Use a repository typed by hand. Returns false (and changes nothing) for blank input. */
  selectCustomRepository(name: string): boolean;
  selectModel(model: ModelChoice): void;
  selectTemplate(template: BuilderDraftState["template"]): void;
  setVm(on: boolean): void;
  setXfce(on: boolean): void;
  /** Replace the prompt, e.g. with a Raw Note. */
  loadPrompt(prompt: string): void;
  /**
   * Fill the draft for working on selected issues: the repository and branch, the prompt, the
   * workspace name, and "web app" and "Grill with Docs" off so the prompt shown is all the agent receives. Asks before
   * replacing a different prompt; resolves false (changing nothing) when the operator declines.
   */
  loadIssueWork(work: IssueWork): Promise<boolean>;
  /** Host the next workspace on this running sandbox, or launch a new one with null. */
  chooseSandbox(sandboxId: string | null): void;
  /** The sandboxes the current draft may use and the one selected (null: launch a new one). */
  sandboxSelection(): { eligible: SandboxSummary[]; selectedId: string | null };

  /** Load the available models and make the default the selected one. */
  loadModels(): Promise<void>;
  /** Start on the Default Repository unless a repository is already chosen. */
  preselectDefaultRepository(): void;

  /** Launch the draft. Does nothing while submitting or when it names neither a repository nor a prompt. */
  submit(): Promise<void>;
  relaunch(app: { app_id: string }, options?: { resume?: boolean }): Promise<void>;
  /** Follow a Launch Request until it is ready or failed. */
  track(requestId: string): Promise<void>;
  dismissLaunch(): void;
  /** Returns a function that stops following launches. */
  start(): () => void;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function createBuilder(deps: BuilderDeps, initial: Partial<BuilderState> = {}): Builder {
  const store = createStore<BuilderState>({
    draft: initialDraft(),
    models: [DEFAULT_MODEL],
    submitting: false,
    activeLaunch: null,
    sandboxChoice: { mode: "auto" },
    ...initial,
  });
  const edit = (rule: (draft: BuilderDraftState) => BuilderDraftState) =>
    store.update((state) => ({ ...state, draft: rule(state.draft) }));

  let observer: LaunchObserver | null = null;
  function launchObserver(): LaunchObserver {
    observer ??= createLaunchObserver({
      request: async (id, signal) => {
        const res = await fetch(`/api/launches/${encodeURIComponent(id)}`, { signal, cache: "no-store" });
        return { ok: res.ok, status: res.status, json: () => res.json() as Promise<LaunchStatusResponse> };
      },
      publish: (activeLaunch) => store.set({ activeLaunch }),
      refresh: () => deps.inventory.reloadSilently(),
      setRequestId: deps.browser.setLaunchId,
    });
    return observer;
  }
  const track = (requestId: string) => launchObserver().track(requestId);

  async function loadModels() {
    try {
      const res = await fetch("/api/models", { cache: "no-store" });
      const items: ModelChoice[] = res.ok ? await res.json() : [];
      if (!Array.isArray(items) || items.length === 0) return;
      const chosen = items.find((m) => m.is_default) ?? items[0];
      store.set({ models: items });
      edit((d) => ({
        ...d,
        provider: chosen.provider,
        model: chosen.model,
        thought_level:
          d.provider === chosen.provider && d.model === chosen.model && d.thought_level
            ? d.thought_level
            : (chosen.default_thought_level ?? ""),
      }));
    } catch (err) {
      console.error("Failed fetching models:", err);
    }
  }

  function sandboxSelection() {
    const { draft, sandboxChoice } = store.snapshot();
    const { sandboxes, apps } = deps.inventory.snapshot();
    const eligible = eligibleSandboxes(sandboxes, requirementsFor(launchRequestBody(draft, deps.profile.current())));
    return { eligible, selectedId: resolveChoice(sandboxChoice, eligible, apps) };
  }

  async function submit() {
    const { draft, submitting } = store.snapshot();
    if (!canLaunch(draft) || submitting) return;
    const { selectedId } = sandboxSelection();
    store.set({ submitting: true });
    try {
      const res = await fetch("/api/apps", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(launchRequestBody(draft, deps.profile.current(), selectedId)),
      });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const data = (await res.json()) as { request_id: string };
      const next = deps.defaultRepository.defaultSelection();
      store.set({ sandboxChoice: { mode: "auto" } });
      edit((d) => ({
        ...d,
        prompt: "",
        name: "",
        repo: next?.repo ?? null,
        branch: next?.branch ?? "",
        web_app: false,
        grill_with_docs: true,
      }));
      await deps.inventory.reloadSilently();
      await track(data.request_id);
    } catch (err) {
      deps.notify(`Launch failed: ${message(err)}`, "error");
    } finally {
      store.set({ submitting: false });
    }
  }

  async function relaunch(app: { app_id: string }, { resume = false }: { resume?: boolean } = {}) {
    if (!app?.app_id) return;
    try {
      const suffix = resume ? "?resume=true" : "";
      const res = await fetch(`/api/apps/${encodeURIComponent(app.app_id)}/relaunch${suffix}`, { method: "POST" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const data = (await res.json()) as { request_id: string };
      await deps.inventory.reloadSilently();
      await track(data.request_id);
    } catch (err) {
      deps.notify(`Relaunch failed: ${message(err)}`, "error");
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    update: (patch) => edit((d) => ({ ...d, ...patch })),
    toggleRepository(repo) {
      if (store.snapshot().draft.repo === repo.full_name) edit(draftRules.clearRepository());
      else edit(draftRules.selectRepository(repo.full_name, repo.default_branch || "main"));
    },
    clearRepository: () => edit(draftRules.clearRepository()),
    selectCustomRepository(name) {
      const repo = name.trim();
      if (!repo) return false;
      edit((d) => draftRules.selectRepository(repo, d.branch || "main")(d));
      return true;
    },
    selectModel: (model) => edit(draftRules.selectModel(model)),
    selectTemplate: (template) => edit(draftRules.selectTemplate(template)),
    setVm: (on) => edit(draftRules.setVm(on)),
    setXfce: (on) => edit(draftRules.setXfce(on)),
    loadPrompt: (prompt) => edit((d) => ({ ...d, prompt })),
    async loadIssueWork(work) {
      const current = store.snapshot().draft.prompt.trim();
      if (current && current !== work.prompt.trim()) {
        const accepted = await deps.confirm({
          title: "Replace Builder prompt?",
          message: "The Builder already has a prompt. Replace it with the selected issues?",
          confirmLabel: "Replace",
        });
        if (!accepted) return false;
      }
      edit((d) => ({
        ...draftRules.selectRepository(work.repo, work.branch)(d),
        prompt: work.prompt,
        name: work.name,
        web_app: false,
        grill_with_docs: false,
      }));
      return true;
    },
    chooseSandbox: (sandboxId) =>
      store.set({ sandboxChoice: sandboxId === null ? { mode: "new" } : { mode: "existing", sandboxId } }),
    sandboxSelection,
    loadModels,
    preselectDefaultRepository() {
      const selection = deps.defaultRepository.defaultSelection();
      if (selection) edit((d) => (d.repo ? d : { ...d, ...selection }));
    },
    submit,
    relaunch,
    track,
    dismissLaunch: () => observer?.dismiss(),
    start() {
      return () => {
        observer?.destroy();
        observer = null;
      };
    },
  };
}
