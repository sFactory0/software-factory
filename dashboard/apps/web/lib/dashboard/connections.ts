import {
  ModalLoginAttemptSchema,
  StoredModalProfilesViewSchema,
  type HostConfigItem,
  type ModalLoginAttempt,
  type StoredModalProfile,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Confirm, Notify } from "./feedback";
import type { HostConfigState } from "./host-config";
import { createStore, type Observable } from "./store";

const API = "/api/host-config/modal-profiles";
const LOGIN_POLL_MS = 2500;
const TERMINAL_LOGIN = new Set(["success", "error", "cancelled", "expired"]);

export interface ModalProfilesState {
  profiles: StoredModalProfile[];
  /** The name of the default profile, or null when there are none. */
  defaultName: string | null;
  /**
   * `idle` before the first load, `ready` once the backend answered, `unavailable` when it did not.
   * The Setup Checklist treats anything but `ready` as unknown, never as missing.
   */
  status: "idle" | "ready" | "unavailable";
  /** The one browser sign-in attempt, while it waits or after it ends in a way the operator must see. */
  login: ModalLoginAttempt | null;
}

export type ConnectionOutcome = { ok: true } | { ok: false; error: string };
export type LoginOutcome = { ok: true; attempt: ModalLoginAttempt } | { ok: false; error: string };

/** What an operator types to add a profile or replace its token. The secret is sent once and never kept. */
export interface ModalCredentials {
  tokenId: string;
  tokenSecret: string;
}

export type LoginMode = "add" | "replace";

/**
 * The Modal Profiles of the Connections section (ADR 0130, decisions 14 and 15; ADR 0173). A browser sign-in
 * creates a Modal Token Flow and polls it here, so the attempt outlives a trip to another dashboard section.
 * The backend verifies credentials against Modal before storing, so a rejected save changes nothing here.
 * After every change the Modal Profile selector reloads, because it lists the same profiles.
 */
export interface Connections extends Observable<ModalProfilesState> {
  /** Load the stored profiles. A failure is logged and marks the module unavailable; it never throws. */
  load(): Promise<void>;
  add(name: string, credentials: ModalCredentials, environment: string): Promise<ConnectionOutcome>;
  replaceToken(name: string, credentials: ModalCredentials): Promise<ConnectionOutcome>;
  /** Start a modal.com sign-in. The returned attempt carries the URL the operator must open. */
  startLogin(name: string, environment: string, mode: LoginMode): Promise<LoginOutcome>;
  cancelLogin(id: string): Promise<ConnectionOutcome>;
  /** Forget a finished attempt the operator has seen; a waiting attempt is cancelled first by the view. */
  dismissLogin(): void;
  setDefault(name: string): Promise<ConnectionOutcome>;
  /** Ask first, then remove. The backend refuses while something uses the profile and says what. */
  remove(name: string): Promise<ConnectionOutcome>;
}

export interface ConnectionsDeps {
  notify: Notify;
  confirm: Confirm;
  /** Called after a change so the Modal Profile selector shows the same profiles. */
  reloadSelector: () => Promise<void>;
  interval?: (fn: () => void, ms: number) => ReturnType<typeof setInterval>;
  clearInterval?: (handle: ReturnType<typeof setInterval>) => void;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function createConnections(
  { notify, confirm, reloadSelector, interval, clearInterval: clear }: ConnectionsDeps,
  initial: Partial<ModalProfilesState> = {},
): Connections {
  const store = createStore<ModalProfilesState>({
    profiles: [],
    defaultName: null,
    status: "idle",
    login: null,
    ...initial,
  });
  const timer = interval ?? setInterval;
  const clearTimer = clear ?? clearInterval;
  let poll: ReturnType<typeof setInterval> | null = null;
  let pollId: string | null = null;
  let polling = false;

  function stopPolling() {
    if (poll !== null) clearTimer(poll);
    poll = null;
    pollId = null;
  }

  function startPolling(id: string) {
    stopPolling();
    pollId = id;
    poll = timer(() => void refreshLogin(id), LOGIN_POLL_MS);
  }

  function finishLogin(login: ModalLoginAttempt) {
    stopPolling();
    if (login.status === "success") {
      store.set({ login: null });
      const verb = login.mode === "replace" ? "reconnected" : "connected";
      notify(`Modal Profile “${login.name}” ${verb}${login.workspace ? ` to ${login.workspace}` : ""}.`, "success");
      void refreshProfileList().catch((err) => console.error("Failed refreshing Modal Profiles:", err));
    } else if (login.status === "cancelled") {
      store.set({ login: null });
      notify("Modal sign-in cancelled.", "success");
    } else {
      store.set({ login });
      notify(`Modal sign-in failed: ${login.error ?? "The attempt did not complete."}`, "error");
    }
  }

  async function refreshProfileList() {
    await load();
    await reloadSelector();
  }

  async function refreshLogin(id: string) {
    if (pollId !== id || polling) return;
    polling = true;
    try {
      const res = await fetch(`${API}/login/${encodeURIComponent(id)}`, { cache: "no-store" });
      const current = store.snapshot().login;
      if (pollId !== id || current?.id !== id) return;
      if (res.status === 404) {
        finishLogin({ ...current, status: "error", url: null, error: "This sign-in attempt was interrupted. Start again." });
        return;
      }
      if (!res.ok) return;
      const login = ModalLoginAttemptSchema.parse(await res.json());
      if (pollId !== id) return;
      if (!TERMINAL_LOGIN.has(login.status)) {
        store.set({ login });
        return;
      }
      finishLogin(login);
    } catch {
      // A transient failure keeps the attempt and its last state; the next poll tries again.
    } finally {
      polling = false;
    }
  }

  async function load() {
    try {
      const res = await fetch(API, { cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const view = StoredModalProfilesViewSchema.parse(await res.json());
      store.set({ profiles: view.profiles, defaultName: view.default, status: "ready" });
    } catch (err) {
      console.error("Failed loading Modal Profiles:", err);
      store.set({ status: "unavailable" });
    }
  }

  /** One request: adopt the returned list, refresh the selector, and toast the result. Failures are an outcome. */
  async function change(
    path: string,
    init: RequestInit,
    success: string,
    failure: string,
  ): Promise<ConnectionOutcome> {
    try {
      const res = await fetch(`${API}${path}`, { cache: "no-store", ...init });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const view = StoredModalProfilesViewSchema.parse(await res.json());
      store.set({ profiles: view.profiles, defaultName: view.default, status: "ready" });
      notify(success, "success");
      await reloadSelector();
      return { ok: true };
    } catch (err) {
      const error = message(err);
      notify(`${failure}: ${error}`, "error");
      return { ok: false, error };
    }
  }

  const secret = ({ tokenId, tokenSecret }: ModalCredentials) => ({
    token_id: tokenId.trim(),
    token_secret: tokenSecret.trim(),
  });
  const named = (name: string) => encodeURIComponent(name);

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    async startLogin(name, environment, mode) {
      try {
        const res = await fetch(`${API}/login`, {
          method: "POST",
          cache: "no-store",
          ...json({ name: name.trim(), environment: environment.trim() || null, mode }),
        });
        if (!res.ok) throw new Error((await extractApiError(res)).message);
        const attempt = ModalLoginAttemptSchema.parse(await res.json());
        store.set({ login: attempt });
        if (TERMINAL_LOGIN.has(attempt.status)) {
          finishLogin(attempt);
        } else if (attempt.url) {
          startPolling(attempt.id);
          void refreshLogin(attempt.id);
        }
        return { ok: true, attempt };
      } catch (err) {
        const error = message(err);
        notify(`Starting the Modal sign-in failed: ${error}`, "error");
        return { ok: false, error };
      }
    },
    dismissLogin() {
      stopPolling();
      store.set({ login: null });
    },
    async cancelLogin(id) {
      try {
        const res = await fetch(`${API}/login/${encodeURIComponent(id)}/cancel`, { method: "POST", cache: "no-store" });
        if (!res.ok) throw new Error((await extractApiError(res)).message);
        const login = ModalLoginAttemptSchema.parse(await res.json());
        if (login.status === "success") {
          finishLogin(login);
        } else {
          stopPolling();
          store.set({ login });
          notify("Modal sign-in cancelled.", "success");
        }
        return { ok: true };
      } catch (err) {
        const error = message(err);
        notify(`Cancelling the Modal sign-in failed: ${error}`, "error");
        return { ok: false, error };
      }
    },
    add: (name, credentials, environment) =>
      change(
        "",
        { method: "POST", ...json({ name: name.trim(), ...secret(credentials), environment: environment.trim() || null }) },
        `Modal Profile “${name.trim()}” added.`,
        "Adding the Modal Profile failed",
      ),
    replaceToken: (name, credentials) =>
      change(
        `/${named(name)}/token`,
        { method: "PUT", ...json(secret(credentials)) },
        `Token for “${name}” replaced.`,
        `Replacing the token for “${name}” failed`,
      ),
    setDefault: (name) =>
      change(`/${named(name)}/default`, { method: "PUT" }, `“${name}” is now the default.`, `Setting “${name}” as default failed`),
    async remove(name) {
      const accepted = await confirm({
        title: `Remove Modal Profile “${name}”?`,
        message: "Its token is deleted from this Factory Backend. Sandboxes already running keep working.",
        confirmLabel: "Remove",
        destructive: true,
      });
      if (!accepted) return { ok: false, error: "Cancelled." };
      return change(`/${named(name)}`, { method: "DELETE" }, `Modal Profile “${name}” removed.`, `Removing “${name}” failed`);
    },
  };
}

/** The GitHub access card's facts, read from Host Configuration: the token Connection, the organization, and the App. */
export interface GitHubAccess {
  token: HostConfigItem | undefined;
  organization: HostConfigItem | undefined;
  appId: HostConfigItem | undefined;
  installationId: HostConfigItem | undefined;
  privateKey: HostConfigItem | undefined;
  /**
   * Both are saved. `null` while Host Configuration has not loaded or does not list them, so nothing is
   * reported missing before it is known.
   */
  connected: boolean | null;
}

export function githubAccess(hostConfig: Pick<HostConfigState, "settings" | "credentials" | "status">): GitHubAccess {
  const token = hostConfig.credentials.find((item) => item.key === "gh_token");
  const organization = hostConfig.settings.find((item) => item.key === "gh_org_name");
  const appId = hostConfig.settings.find((item) => item.key === "github_app_id");
  const installationId = hostConfig.settings.find((item) => item.key === "github_app_installation_id");
  const privateKey = hostConfig.credentials.find((item) => item.key === "github_app_private_key");
  const known = hostConfig.status === "ready" && !!token && !!organization;
  const connected = known ? !!token.configured && !!organization.configured : null;
  return { token, organization, appId, installationId, privateKey, connected };
}

/** Keys the Connections section owns, which General's host defaults must not list a second time. */
export const CONNECTION_SETTING_KEYS: readonly string[] = [
  "gh_org_name",
  "github_app_id",
  "github_app_installation_id",
  "tunnel_domain",
  "resource_plane_domain",
];
