import {
  GitHubConnectionViewSchema,
  GitHubManifestStartSchema,
  GitHubRemoveConnectionSchema,
  type GitHubConnectionView,
  type GitHubManifestStart,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";
import type { Confirm, Notify } from "./feedback";
import { createStore, type Observable } from "./store";

const API = "/api/github-app";

export interface GithubConnectionState {
  /**
   * `idle` before the first load, `ready` once the backend answered, `unavailable` when it did not.
   */
  status: "idle" | "ready" | "unavailable";
  view: GitHubConnectionView | null;
  /** A created App Manifest form waiting for the browser to POST it to GitHub. */
  manifestForm: { manifest_url: string; manifest: Record<string, unknown>; state: string } | null;
  notice: string;
}

export type GithubConnectionOutcome = { ok: true } | { ok: false; error: string };

export interface GithubConnection extends Observable<GithubConnectionState> {
  load(): Promise<void>;
  startManifest(accountType: "organization" | "user", organization: string): Promise<GithubConnectionOutcome>;
  clearManifestForm(): void;
  verify(): Promise<GithubConnectionOutcome>;
  remove(): Promise<GithubConnectionOutcome>;
  importApp(appId: string, installationId: string, privateKey: string): Promise<GithubConnectionOutcome>;
}

export interface GithubConnectionDeps {
  notify: Notify;
  confirm: Confirm;
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function createGithubConnection(
  { notify, confirm }: GithubConnectionDeps,
  initial: Partial<GithubConnectionState> = {},
): GithubConnection {
  const store = createStore<GithubConnectionState>({
    status: "idle",
    view: null,
    manifestForm: null,
    notice: "",
    ...initial,
  });

  async function load() {
    try {
      const res = await fetch(API, { cache: "no-store" });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const view = GitHubConnectionViewSchema.parse(await res.json());
      store.set({ status: "ready", view });
    } catch (err) {
      console.error("Failed loading GitHub Organization Connection:", err);
      store.set({ status: "unavailable" });
    }
  }

  async function change(
    path: string,
    init: RequestInit,
    success: string,
    failure: string,
  ): Promise<GithubConnectionOutcome> {
    try {
      const res = await fetch(`${API}${path}`, { cache: "no-store", ...init });
      if (!res.ok) throw new Error((await extractApiError(res)).message);
      const body = await res.json();
      if (path === "/connection" && init.method === "DELETE") {
        GitHubRemoveConnectionSchema.parse(body);
        await load();
        store.set({ notice: success });
      } else {
        const view = GitHubConnectionViewSchema.parse(body);
        store.set({ status: "ready", view, notice: success });
      }
      notify(success, "success");
      return { ok: true };
    } catch (err) {
      const error = message(err);
      store.set({ status: store.snapshot().status === "idle" ? "unavailable" : store.snapshot().status });
      notify(`${failure}: ${error}`, "error");
      return { ok: false, error };
    }
  }

  return {
    snapshot: store.snapshot,
    subscribe: store.subscribe,
    load,
    async startManifest(accountType, organization) {
      try {
        const res = await fetch(`${API}/connection/manifest`, {
          method: "POST",
          cache: "no-store",
          ...json({ account_type: accountType, organization: organization.trim() }),
        });
        if (!res.ok) throw new Error((await extractApiError(res)).message);
        const started: GitHubManifestStart = GitHubManifestStartSchema.parse(await res.json());
        store.set({
          manifestForm: {
            manifest_url: started.manifest_url,
            manifest: started.manifest,
            state: started.flow_state,
          },
          notice: "Continue to GitHub to create and install the GitHub App.",
        });
        return { ok: true };
      } catch (err) {
        const error = message(err);
        notify(`Starting the GitHub Organization Connection failed: ${error}`, "error");
        return { ok: false, error };
      }
    },
    clearManifestForm() {
      store.set({ manifestForm: null });
    },
    verify: () =>
      change(
        "/connection/verify",
        { method: "POST" },
        "GitHub Organization Connection verified.",
        "Verifying the GitHub Organization Connection failed",
      ),
    async remove() {
      const accepted = await confirm({
        title: "Remove the GitHub Organization Connection?",
        message:
          "The saved GitHub App credentials and connection state are deleted from this Factory Host. Installed sandboxes keep working until their launch ends.",
        confirmLabel: "Remove connection",
        destructive: true,
      });
      if (!accepted) return { ok: false, error: "Cancelled." };
      return change(
        "/connection",
        { method: "DELETE" },
        "GitHub Organization Connection removed.",
        "Removing the GitHub Organization Connection failed",
      );
    },
    importApp: (appId, installationId, privateKey) =>
      change(
        "",
        {
          method: "PUT",
          ...json({
            app_id: appId.trim(),
            installation_id: installationId.trim(),
            private_key: privateKey,
          }),
        },
        "Existing GitHub App credentials verified and imported.",
        "Importing the GitHub App credentials failed",
      ),
  };
}
