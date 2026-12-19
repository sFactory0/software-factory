import { createSignInApi, type RequestFn, type SignInApi } from "@/lib/sign-ins/api";
import { isActiveLogin, usesBrowserLogin, type ModalImportReport, type ProviderAccount, type SignInProvider } from "@/lib/sign-ins/types";
import { createStore, type Observable } from "./store";

/** Every Provider Account card and Sign-in of the Factory Host (spec section 9), as the Providers tabs and Quotas show them. */
export interface SignInAccountsState {
  accounts: ProviderAccount[];
  providers: SignInProvider[];
  /** False until the first read answers, so the tabs can say they are loading. */
  loaded: boolean;
  /** The last failed read or change. The next success clears it. */
  error: string;
  /** The account or Sign-in whose change is in flight ("new" while an account is being added). One change at a time. */
  busyId: string | null;
}

export interface SignInAccountsDeps {
  request?: RequestFn;
  interval?: (fn: () => void, ms: number) => ReturnType<typeof setInterval>;
  clearInterval?: (handle: ReturnType<typeof setInterval>) => void;
  now?: () => number;
}

export interface SignInAccounts extends Observable<SignInAccountsState> {
  /** Re-read every account and Sign-in. */
  load(): Promise<void>;
  /**
   * Begin polling while a Providers tab or the Quotas page shows Sign-ins. A Provider scopes the reads to its accounts
   * (`?provider=`); none reads every account. Returns the stop function; starts nest.
   */
  start(provider?: string): () => void;
  createAccount(provider: string, name: string): Promise<boolean>;
  renameAccount(accountId: string, name: string): Promise<boolean>;
  setPrimary(accountId: string): Promise<boolean>;
  removeAccount(accountId: string): Promise<boolean>;
  addSignIn(accountId: string): Promise<boolean>;
  renameSignIn(signInId: string, name: string): Promise<boolean>;
  removeSignIn(signInId: string): Promise<boolean>;
  beginLogin(signInId: string): Promise<boolean>;
  submitCode(signInId: string, code: string): Promise<boolean>;
  cancelLogin(signInId: string): Promise<boolean>;
  saveKey(signInId: string, key: string): Promise<boolean>;
  check(signInId: string): Promise<boolean>;
  recover(signInId: string): Promise<boolean>;
  /** Upgrade path: import saved Codex and Claude logins from configured Modal working volumes once. Returns the report, or null on failure. */
  importModalVolumes(): Promise<ModalImportReport | null>;
  clearError(): void;
}

/** The intent methods and state a page receives through `useModule`. */
export type SignInAccountActions = Omit<SignInAccounts, keyof Observable<SignInAccountsState>>;

/** While a login runs, its poll advances the flow every few seconds (spec section 9); otherwise the list refreshes slowly. */
const ACTIVE_TICK_MS = 3_000;
const IDLE_RELOAD_MS = 15_000;

const failure = (error: unknown) => (error instanceof Error ? error.message : "Sign-in update failed");

export function createSignInAccounts(
  deps: SignInAccountsDeps = {},
  initial: Partial<SignInAccountsState> = {},
): SignInAccounts {
  const api: SignInApi = createSignInApi(deps.request);
  const timer = deps.interval ?? setInterval;
  const clear = deps.clearInterval ?? clearInterval;
  const now = deps.now ?? Date.now;
  const store = createStore<SignInAccountsState>({
    accounts: [],
    providers: [],
    loaded: false,
    error: "",
    busyId: null,
    ...initial,
  });
  let seq = 0;
  let starts = 0;
  let scope: string | undefined;
  let handle: ReturnType<typeof setInterval> | null = null;
  let lastLoad = Number.NEGATIVE_INFINITY;

  async function load(): Promise<void> {
    const id = ++seq;
    try {
      const data = await api.list(scope);
      if (id !== seq) return;
      lastLoad = now();
      store.set({ accounts: data.accounts, providers: data.providers, loaded: true, error: "" });
    } catch (error) {
      if (id === seq) store.set({ loaded: true, error: failure(error) });
    }
  }

  async function tick(): Promise<void> {
    const logins = store
      .snapshot()
      .accounts.flatMap((account) => account.sign_ins)
      .filter((sign) => isActiveLogin(sign.login));
    if (logins.length === 0 && now() - lastLoad < IDLE_RELOAD_MS) return;
    await Promise.allSettled(logins.map((sign) => api.pollLogin(sign.id)));
    await load();
  }

  /** One change at a time: a second request while one is in flight is refused, and the list reloads after success. */
  async function act(busyId: string, change: () => Promise<void>): Promise<boolean> {
    if (store.snapshot().busyId !== null) return false;
    store.set({ busyId, error: "" });
    try {
      await change();
      await load();
      return true;
    } catch (error) {
      store.set({ error: failure(error) });
      return false;
    } finally {
      store.set({ busyId: null });
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    start(provider) {
      starts += 1;
      scope = provider;
      if (starts === 1) {
        void load();
        handle = timer(() => void tick(), ACTIVE_TICK_MS);
      }
      return () => {
        starts = Math.max(0, starts - 1);
        if (starts === 0 && handle !== null) {
          clear(handle);
          handle = null;
        }
      };
    },
    /** Adding an account creates its card with one unsigned Sign-in, then starts that Sign-in's login (spec section 2). */
    createAccount: (provider, name) =>
      act("new", async () => {
        const created = await api.createAccount(provider, name);
        const first = created.sign_ins[0];
        if (first && usesBrowserLogin(provider)) await api.beginLogin(first.id);
      }),
    renameAccount: (accountId, name) => act(accountId, () => api.renameAccount(accountId, name)),
    setPrimary: (accountId) => act(accountId, () => api.setPrimary(accountId)),
    removeAccount: (accountId) => act(accountId, () => api.removeAccount(accountId)),
    addSignIn: (accountId) => act(accountId, () => api.addSignIn(accountId)),
    renameSignIn: (signInId, name) => act(signInId, () => api.renameSignIn(signInId, name)),
    removeSignIn: (signInId) => act(signInId, () => api.removeSignIn(signInId)),
    beginLogin: (signInId) => act(signInId, () => api.beginLogin(signInId)),
    submitCode: (signInId, code) => act(signInId, () => api.submitCode(signInId, code)),
    cancelLogin: (signInId) => act(signInId, () => api.cancelLogin(signInId)),
    saveKey: (signInId, key) => act(signInId, () => api.saveKey(signInId, key)),
    check: (signInId) => act(signInId, () => api.check(signInId)),
    recover: (signInId) => act(signInId, () => api.recover(signInId)),
    async importModalVolumes() {
      if (store.snapshot().busyId !== null) return null;
      store.set({ busyId: "import-modal", error: "" });
      try {
        const report = await api.importModalVolumes();
        await load();
        return report;
      } catch (error) {
        store.set({ error: failure(error) });
        return null;
      } finally {
        store.set({ busyId: null });
      }
    },
    clearError: () => store.set({ error: "" }),
  };
}
