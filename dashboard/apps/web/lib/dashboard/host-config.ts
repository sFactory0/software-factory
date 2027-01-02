import {
  HostConfigRemoveResponseSchema,
  HostConfigSaveResponseSchema,
  HostConfigSshKeyRotateResponseSchema,
  HostConfigViewSchema,
  type HostConfigItem,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Notify } from "./feedback";
import { createStore, type Observable } from "./store";

export interface HostConfigState {
  /** Non-secret Host Configuration values (git identity, timezone, tunnel domain, SSH public key). */
  settings: HostConfigItem[];
  /** Connections: secret values the backend never returns, only a masked hint. Empty until a slice registers one. */
  credentials: HostConfigItem[];
  /**
   * `idle` before the first load, `ready` once the backend answered, `unavailable` when it did not.
   * The Setup Checklist treats anything but `ready` as unknown, never as missing.
   */
  status: "idle" | "ready" | "unavailable";
}

export type HostConfigOutcome = { ok: true } | { ok: false; error: string };
export type HostConfigRotateOutcome = { ok: true; privateKey: string } | { ok: false; error: string };

/**
 * The Factory Backend's Host Configuration as the dashboard edits it (ADR 0130). Owns loading the
 * registered keys, saving or removing one, and the timezone proposal: a Factory Host has no
 * maintainer timezone, so the form starts from the browser's until one is saved.
 */
export interface HostConfig extends Observable<HostConfigState> {
  /** Load every registered key. A failure is logged and marks the module unavailable; it never throws. */
  load(): Promise<void>;
  /** Save one value, adopt the saved view and toast the result. Failures are an outcome, not a throw. */
  save(key: string, value: string): Promise<HostConfigOutcome>;
  /** Remove the saved value, falling back to the default (if any), and toast the result. */
  remove(key: string): Promise<HostConfigOutcome>;
  /** Generate and store a new sandbox SSH key pair; the returned private key is shown once. */
  rotateSshKey(): Promise<HostConfigRotateOutcome>;
  /** One registered key's view, or undefined before it loads. */
  item(key: string): HostConfigItem | undefined;
  /** The value a form should start from: the stored value, else the proposal, else empty. */
  startingValue(key: string): string;
  /** A suggested value for a key with nothing stored, or null. Only the timezone has one. */
  proposal(key: string): string | null;
}

export interface HostConfigDeps {
  notify: Notify;
  /** The browser's IANA timezone, or null when it cannot be determined. */
  timezone?: () => string | null;
}

/** The browser's IANA timezone (`Intl.DateTimeFormat().resolvedOptions().timeZone`). */
export function browserTimezone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function createHostConfig(
  { notify, timezone = browserTimezone }: HostConfigDeps,
  initial: Partial<HostConfigState> = {},
): HostConfig {
  const store = createStore<HostConfigState>({ settings: [], credentials: [], status: "idle", ...initial });

  const find = (key: string) =>
    store.snapshot().settings.find((i) => i.key === key) ?? store.snapshot().credentials.find((i) => i.key === key);

  function adopt(item: HostConfigItem) {
    const swap = (list: HostConfigItem[]) => list.map((i) => (i.key === item.key ? item : i));
    store.update((s) => ({ ...s, settings: swap(s.settings), credentials: swap(s.credentials) }));
  }

  async function load() {
    try {
      const res = await fetch("/api/host-config", { cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const view = HostConfigViewSchema.parse(await res.json());
      store.set({ settings: view.settings, credentials: view.credentials, status: "ready" });
    } catch (err) {
      console.error("Failed loading Host Configuration:", err);
      store.set({ status: "unavailable" });
    }
  }

  /** One PUT or DELETE of a key: adopt the view the backend returns and toast the result. */
  async function change(
    key: string,
    init: RequestInit,
    parse: (body: unknown) => HostConfigItem,
    verb: "save" | "remove",
  ): Promise<HostConfigOutcome> {
    const label = find(key)?.label ?? key;
    try {
      const res = await fetch(`/api/host-config/${encodeURIComponent(key)}`, { cache: "no-store", ...init });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      adopt(parse(await res.json()));
      notify(verb === "save" ? `${label} saved.` : `${label} removed.`, "success");
      return { ok: true };
    } catch (err) {
      const error = message(err);
      notify(`${verb === "save" ? "Saving" : "Removing"} ${label} failed: ${error}`, "error");
      return { ok: false, error };
    }
  }

  async function rotateSshKey(): Promise<HostConfigRotateOutcome> {
    const label = "Sandbox SSH key";
    try {
      const res = await fetch("/api/host-config/ssh-key/rotate", { cache: "no-store", method: "POST" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const body = HostConfigSshKeyRotateResponseSchema.parse(await res.json());
      adopt(body.item);
      notify(`${label} rotated.`, "success");
      return { ok: true, privateKey: body.private_key };
    } catch (err) {
      const error = message(err);
      notify(`Rotating ${label} failed: ${error}`, "error");
      return { ok: false, error };
    }
  }

  const proposal = (key: string): string | null => {
    const item = find(key);
    if (!item || item.type !== "timezone" || item.configured) return null;
    return timezone();
  };

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    save: (key, value) =>
      change(
        key,
        { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value }) },
        (body) => HostConfigSaveResponseSchema.parse(body).item,
        "save",
      ),
    remove: (key) =>
      change(key, { method: "DELETE" }, (body) => HostConfigRemoveResponseSchema.parse(body).item, "remove"),
    rotateSshKey,
    item: find,
    startingValue: (key) => find(key)?.value ?? proposal(key) ?? "",
    proposal,
  };
}
