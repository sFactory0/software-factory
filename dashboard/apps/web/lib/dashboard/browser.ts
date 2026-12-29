/** Persistent key-value storage that never throws: a blocked or full store just reads as empty. */
export interface BrowserStorage {
  get(key: string): string | null;
  set(key: string, value: string): void;
}

/**
 * Everything a dashboard module needs from the browser, behind one seam. `windowBrowser` is the
 * production adapter; tests pass a fake.
 */
export interface BrowserPort {
  storage: BrowserStorage;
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
};

/** Storage for server rendering and tests that need none. */
export const noStorage: BrowserStorage = { get: () => null, set: () => undefined };
