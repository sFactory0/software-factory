import { createStore, type Observable } from "./store";

/** One issue node in the saved dependency snapshot. */
export interface DependencyNode {
  key: string;
  repo: string;
  number: number;
  title: string;
  url: string;
  state: string;
  ready: boolean;
  blocked: boolean;
  context: boolean;
  in_cycle: boolean;
}

export interface DependencyEdge {
  blocker: string;
  dependent: string;
  in_cycle: boolean;
}

export interface DependencyGraph {
  repo: string;
  nodes: DependencyNode[];
  edges: DependencyEdge[];
  cycles: string[][];
  mermaid: string;
  open_issues: number;
  refreshed_at: string;
}

export interface AutomationGraphState {
  repo: string;
  graph: DependencyGraph | null;
  loading: boolean;
  refreshing: boolean;
  error: string;
}

export interface AutomationGraphDeps {
  request?: typeof fetch;
}

export interface AutomationGraph extends Observable<AutomationGraphState> {
  load(repo: string): Promise<void>;
  refresh(): Promise<void>;
  clearError(): void;
}

const message = (error: unknown) => error instanceof Error ? error.message : String(error);

export function cycleLabels(graph: DependencyGraph): string[] {
  return graph.cycles.map((cycle) =>
    cycle
      .map((key) => {
        const node = graph.nodes.find((item) => item.key === key);
        if (!node) return key;
        return node.repo === graph.repo ? `#${node.number}` : `${node.repo}#${node.number}`;
      })
      .join(" → "),
  );
}

export function createAutomationGraph(
  deps: AutomationGraphDeps = {},
  initial: Partial<AutomationGraphState> = {},
): AutomationGraph {
  const request: typeof fetch = deps.request ?? ((input, init) => fetch(input, init));
  const store = createStore<AutomationGraphState>({
    repo: "",
    graph: null,
    loading: false,
    refreshing: false,
    error: "",
    ...initial,
  });
  let generation = 0;

  async function json<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await request(url, { cache: "no-store", ...init });
    if (!response.ok) {
      const data = (await response.json().catch(() => null)) as { detail?: string; error?: string } | null;
      throw new Error(data?.detail ?? data?.error ?? `${response.status} ${response.statusText}`);
    }
    return response.json() as Promise<T>;
  }

  async function load(repo: string) {
    if (!repo) {
      generation += 1;
      store.set({ repo: "", graph: null, loading: false, refreshing: false, error: "" });
      return;
    }
    if (repo === store.snapshot().repo && store.snapshot().graph) return;
    const own = ++generation;
    store.set({ repo, graph: null, loading: true, refreshing: false, error: "" });
    try {
      const data = await json<{ repo: string; graph: DependencyGraph | null }>(
        `/api/automation-issue-graph?repo=${encodeURIComponent(repo)}`,
      );
      if (own === generation) store.set({ graph: data.graph, loading: false });
    } catch (error) {
      if (own === generation) store.set({ error: message(error), loading: false });
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    async refresh() {
      const { repo, refreshing } = store.snapshot();
      if (!repo || refreshing) return;
      const own = generation;
      store.set({ refreshing: true, error: "" });
      try {
        const data = await json<{ repo: string; graph: DependencyGraph }>(
          "/api/automation-issue-graph/refresh",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ repo }),
          },
        );
        if (own === generation) store.set({ graph: data.graph, refreshing: false });
      } catch (error) {
        if (own === generation) store.set({ error: message(error), refreshing: false });
      }
    },
    clearError: () => store.set({ error: "" }),
  };
}
