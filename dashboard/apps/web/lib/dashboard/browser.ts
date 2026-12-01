/** Persistent key-value storage that never throws: a blocked or full store just reads as empty. */
export interface BrowserStorage {
  get(key: string): string | null;
  set(key: string, value: string): void;
}

/** A tab opened during a click, so the browser allows it, and shown its address once that is known. */
export interface PendingTab {
  /** Show this address in the tab. */
  navigate(url: string): void;
  /** Close the tab without showing anything, because its address could not be obtained. */
  close(): void;
}

/**
 * Everything a dashboard module needs from the browser, behind one seam. `windowBrowser` is the
 * production adapter; tests pass a fake.
 */
export interface BrowserPort {
  storage: BrowserStorage;
  /**
   * Open a blank tab for a page the dashboard cannot name yet (e.g. a T3 handoff URL). Call it
   * synchronously inside the click that asked for it, before any await, or the browser blocks it.
   * Returns null when the browser refused. The dashboard's own tab is never navigated away.
   */
  openTab(): PendingTab | null;
  /** The `?launch=` request id the page was opened with, if any. */
  pendingLaunchId(): string | null;
  /** Mirror the tracked Launch Request into the URL without adding a history entry. */
  setLaunchId(id: string | null): void;
  /** Ask the browser to warn before the page is closed while `shouldWarn()` is true. Returns a remover. */
  guardUnload(shouldWarn: () => boolean): () => void;
}

const windowStorage: BrowserStorage = {
  get(key) {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch {
      // Ignore storage write errors
    }
  },
};

export const windowBrowser: BrowserPort = {
  storage: windowStorage,
  openTab() {
    if (typeof window === "undefined") return null;
    const tab = window.open("about:blank", "_blank");
    if (!tab) return null;
    try {
      // The page shown here must not be able to reach back into the dashboard.
      tab.opener = null;
    } catch {
      // Ignore browsers that forbid clearing it
    }
    return {
      navigate(url) {
        tab.location.href = url;
      },
      close() {
        tab.close();
      },
    };
  },
  pendingLaunchId() {
    if (typeof window === "undefined") return null;
    return new URLSearchParams(window.location.search).get("launch");
  },
  setLaunchId(id) {
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("launch", id);
    else url.searchParams.delete("launch");
    window.history.replaceState({}, "", url.toString());
  },
  guardUnload(shouldWarn) {
    if (typeof window === "undefined") return () => undefined;
    const warn = (event: BeforeUnloadEvent) => {
      if (shouldWarn()) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  },
};

/** Storage for server rendering and tests that need none. */
export const noStorage: BrowserStorage = { get: () => null, set: () => undefined };
