import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type StateCell<T> = { value: T };
type CallbackCell<T> = { callback: T; deps: unknown[] | undefined };
type EffectCell = { deps: unknown[] | undefined; cleanup: (() => void) | null };

const hooks = vi.hoisted(() => ({
  cells: [] as unknown[],
  cursor: 0,
  dirty: false,
  effects: [] as Array<() => void>,
}));

const sameDeps = (a: unknown[] | undefined, b: unknown[] | undefined) =>
  Boolean(a && b && a.length === b.length && a.every((value, index) => Object.is(value, b[index])));

vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  const cell = (index: number, create: () => unknown): unknown => {
    if (index >= hooks.cells.length) hooks.cells[index] = create();
    return hooks.cells[index];
  };
  return {
    ...actual,
    useState: <T,>(initial: T | (() => T)): [T, (value: T | ((previous: T) => T)) => void] => {
      const index = hooks.cursor++;
      const state = cell(index, () => ({
        value: typeof initial === "function" ? (initial as () => T)() : initial,
      })) as StateCell<T>;
      return [state.value, (value) => {
        state.value = typeof value === "function" ? (value as (previous: T) => T)(state.value) : value;
        hooks.dirty = true;
      }];
    },
    useRef: <T,>(initial: T) => {
      const index = hooks.cursor++;
      return cell(index, () => ({ current: initial })) as { current: T };
    },
    useCallback: <T,>(callback: T, deps?: unknown[]): T => {
      const index = hooks.cursor++;
      const state = cell(index, () => ({ callback, deps })) as CallbackCell<T>;
      if (!sameDeps(state.deps, deps)) {
        state.callback = callback;
        state.deps = deps;
      }
      return state.callback;
    },
    useEffect: (effect: () => void | (() => void), deps?: unknown[]) => {
      const index = hooks.cursor++;
      const state = cell(index, () => ({ deps: undefined, cleanup: null })) as EffectCell;
      if (sameDeps(state.deps, deps)) return;
      state.deps = deps;
      hooks.effects.push(() => {
        state.cleanup?.();
        state.cleanup = effect() ?? null;
      });
    },
  };
});

import { QuotaProvider } from "@/components/quota-provider";

const listeners = new Set<() => void>();
let visibility: "visible" | "hidden" = "visible";

const documentStub = {
  get visibilityState() {
    return visibility;
  },
  addEventListener: vi.fn((type: string, listener: () => void) => {
    if (type === "visibilitychange") listeners.add(listener);
  }),
  removeEventListener: vi.fn((type: string, listener: () => void) => {
    if (type === "visibilitychange") listeners.delete(listener);
  }),
};

function setVisibility(next: "visible" | "hidden") {
  visibility = next;
  for (const listener of [...listeners]) listener();
}

const fetchMock = vi.fn(async () => {
  const response = { history_page: 1, active_run: activeRun ? { id: "run-1" } : null };
  return { ok: true, json: async () => response };
});
let activeRun = false;

function render() {
  hooks.cursor = 0;
  hooks.effects = [];
  QuotaProvider({ children: null });
  const effects = hooks.effects;
  hooks.effects = [];
  for (const run of effects) run();
}

async function settle() {
  for (let index = 0; index < 10; index += 1) await Promise.resolve();
  while (hooks.dirty) {
    hooks.dirty = false;
    render();
    for (let index = 0; index < 10; index += 1) await Promise.resolve();
  }
}

async function mount() {
  hooks.cells = [];
  hooks.cursor = 0;
  hooks.dirty = false;
  hooks.effects = [];
  render();
  await settle();
}

function unmount() {
  for (const entry of hooks.cells) {
    if (entry && typeof entry === "object" && "cleanup" in entry) {
      const effect = entry as EffectCell;
      effect.cleanup?.();
      effect.cleanup = null;
    }
  }
}

async function tick(ms: number) {
  await vi.advanceTimersByTimeAsync(ms);
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("document", documentStub);
  vi.stubGlobal("fetch", fetchMock);
  documentStub.addEventListener.mockClear();
  documentStub.removeEventListener.mockClear();
  fetchMock.mockClear();
  listeners.clear();
  visibility = "visible";
  activeRun = false;
});

afterEach(() => {
  unmount();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("QuotaProvider polling", () => {
  it("reads saved quota state every 60s only while visible and cleans up its timer and listener", async () => {
    await mount();
    expect(fetchMock).not.toHaveBeenCalled();
    await tick(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/quotas?page=1", { cache: "no-store" });

    await tick(59_999);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    visibility = "hidden";
    await tick(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    setVisibility("hidden");
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    visibility = "visible";
    setVisibility("visible");
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(3);

    unmount();
    expect(listeners.size).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
    await tick(60_000);
    setVisibility("visible");
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(documentStub.removeEventListener).toHaveBeenCalledWith("visibilitychange", expect.any(Function));
  });

  it("reads every 2s while a quota run is active and still skips hidden tabs", async () => {
    activeRun = true;
    await mount();
    await tick(0);
    // The active-run transition re-runs the effect, which schedules its own initial read; settle it first.
    await tick(0);
    fetchMock.mockClear();

    await tick(1_999);
    expect(fetchMock).not.toHaveBeenCalled();
    await tick(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await tick(2_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    visibility = "hidden";
    await tick(2_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
