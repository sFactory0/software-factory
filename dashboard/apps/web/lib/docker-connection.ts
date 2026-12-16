import { z } from "zod";

/**
 * Docker Cloud Sandboxes sign in with Docker's device flow. The browser approves a code; the access token and
 * refresh token stay on the Factory Host, so this client only ever sees the account, the scope, and the expiry.
 */
export const DOCKER_LOGIN_PATH = "/api/docker-login";

const DOCKER_HUB_HOSTS = new Set(["docker.io", "registry-1.docker.io", "index.docker.io"]);
const DOCKER_HUB_COMPONENT = /^[a-z0-9]+(?:[._-][a-z0-9]+)*$/;

/** Whether a saved Docker image repository names a public Docker Hub repository (the backend remains authoritative). */
export function isDockerImageRepository(value: string): boolean {
  const parts = value.trim().split("/");
  return (
    parts.length === 3 &&
    DOCKER_HUB_HOSTS.has(parts[0]) &&
    DOCKER_HUB_COMPONENT.test(parts[1]) &&
    DOCKER_HUB_COMPONENT.test(parts[2])
  );
}

const PendingSchema = z.object({
  user_code: z.string(),
  verification_uri: z.string(),
  verification_uri_complete: z.string().nullable(),
  expires_at: z.string(),
  interval: z.number().int().positive(),
});
export type DockerPending = z.infer<typeof PendingSchema>;

export const DockerConnectionSchema = z.object({
  connected: z.boolean(),
  account: z.string().nullable(),
  expires_at: z.string().nullable(),
  scope: z.string().nullable(),
});
export type DockerConnection = z.infer<typeof DockerConnectionSchema>;

/** GET and POST answer with the saved connection and any flow awaiting browser approval. */
export const DockerConnectionViewSchema = z.object({
  connection: DockerConnectionSchema,
  pending: PendingSchema.nullable(),
});
export type DockerConnectionView = z.infer<typeof DockerConnectionViewSchema>;

/** A poll reports the flow's status; `connected` turns true once Docker approved it. */
export const DockerPollSchema = z.object({
  pending: PendingSchema.nullable(),
  status: z.enum(["pending", "connected"]),
  connected: z.boolean(),
  account: z.string().nullable(),
  expires_at: z.string().nullable(),
  scope: z.string().nullable(),
});
export type DockerPollView = z.infer<typeof DockerPollSchema>;

const CancelSchema = z.object({ pending: PendingSchema.nullable() });
const DisconnectSchema = z.object({ connection: DockerConnectionSchema });

/** A refused request keeps its status for the fixed message; the server's detail is never shown. */
export class DockerRequestError extends Error {
  constructor(readonly status: number) {
    super(`Docker request failed (${status})`);
    this.name = "DockerRequestError";
  }
}

async function request<T>(path: string, parse: (body: unknown) => T, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new DockerRequestError(response.status);
  return parse(await response.json());
}

export async function loadDockerConnection(signal?: AbortSignal): Promise<DockerConnectionView> {
  return request(DOCKER_LOGIN_PATH, (body) => DockerConnectionViewSchema.parse(body), { signal });
}

/** Start the device flow; the returned view holds the code the operator approves in the browser. */
export async function startDockerConnection(): Promise<DockerConnectionView> {
  return request(DOCKER_LOGIN_PATH, (body) => DockerConnectionViewSchema.parse(body), { method: "POST" });
}

export async function pollDockerConnection(): Promise<DockerPollView> {
  return request(`${DOCKER_LOGIN_PATH}/poll`, (body) => DockerPollSchema.parse(body), { method: "POST" });
}

export async function cancelDockerConnection(): Promise<{ pending: DockerPending | null }> {
  return request(`${DOCKER_LOGIN_PATH}/cancel`, (body) => CancelSchema.parse(body), { method: "POST" });
}

/** Forget the session on the Factory Host. Docker keeps it valid until it expires. */
export async function disconnectDockerConnection(): Promise<DockerConnection> {
  const view = await request(DOCKER_LOGIN_PATH, (body) => DisconnectSchema.parse(body), { method: "DELETE" });
  return view.connection;
}

export type DockerAction = "load" | "start" | "poll" | "cancel" | "disconnect";

/** The action a button is waiting on; polling runs in the background and never blocks the card. */
export type DockerBusy = Exclude<DockerAction, "poll"> | null;

export interface DockerConnectionSnapshot {
  /** Null until the first load answers. */
  view: DockerConnectionView | null;
  busy: DockerBusy;
  /** A fixed message, because a server detail could carry part of a token. */
  error: string;
}

export interface DockerConnectionClient {
  snapshot(): DockerConnectionSnapshot;
  subscribe(listener: () => void): () => void;
  load(signal?: AbortSignal): Promise<void>;
  start(): Promise<void>;
  poll(): Promise<void>;
  cancel(): Promise<void>;
  disconnect(): Promise<void>;
}

const FAILURE: Record<DockerAction, string> = {
  load: "The Docker connection could not be read.",
  start: "Docker sign-in could not start.",
  poll: "Docker sign-in did not complete.",
  cancel: "Docker sign-in could not be cancelled.",
  disconnect: "Docker could not be disconnected.",
};

export const DOCKER_UNAVAILABLE_MESSAGE = "Docker is temporarily unavailable. Try again.";

/** The fixed text for a failed request: the server's detail is never shown. */
export function dockerFailureMessage(action: DockerAction, err: unknown): string {
  return err instanceof DockerRequestError && err.status === 503 ? DOCKER_UNAVAILABLE_MESSAGE : FAILURE[action];
}

const NO_CONNECTION: DockerConnection = { connected: false, account: null, expires_at: null, scope: null };

function viewFromPoll(view: DockerPollView): DockerConnectionView {
  return {
    connection: {
      connected: view.connected,
      account: view.account,
      expires_at: view.expires_at,
      scope: view.scope,
    },
    pending: view.pending,
  };
}

/**
 * The card's state machine: one snapshot, one subscription, and one method per request. A newer action supersedes an
 * earlier one, so a poll that started before Cancel cannot bring the pending code back.
 */
export function createDockerConnection(): DockerConnectionClient {
  let current: DockerConnectionSnapshot = { view: null, busy: null, error: "" };
  const listeners = new Set<() => void>();
  let version = 0;
  let pollInFlight = false;

  function set(patch: Partial<DockerConnectionSnapshot>) {
    current = { ...current, ...patch };
    for (const listener of listeners) listener();
  }

  async function act(action: Exclude<DockerAction, "poll">, run: () => Promise<DockerConnectionView>) {
    const started = ++version;
    set({ busy: action, error: "" });
    try {
      const view = await run();
      if (started === version) set({ view });
    } catch (err) {
      if (started === version) set({ error: dockerFailureMessage(action, err) });
    } finally {
      if (started === version) set({ busy: null });
    }
  }

  return {
    snapshot: () => current,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    async load(signal?: AbortSignal) {
      const started = ++version;
      set({ busy: "load", error: "" });
      try {
        const view = await loadDockerConnection(signal);
        if (started === version && !signal?.aborted) set({ view });
      } catch (err) {
        if (started === version && !signal?.aborted) set({ error: dockerFailureMessage("load", err) });
      } finally {
        if (started === version) set({ busy: null });
      }
    },
    async start() {
      await act("start", startDockerConnection);
    },
    async poll() {
      if (pollInFlight) return;
      pollInFlight = true;
      const started = version;
      try {
        const result = await pollDockerConnection();
        if (started === version) set({ view: viewFromPoll(result), error: "" });
      } catch (err) {
        if (started === version) set({ error: dockerFailureMessage("poll", err) });
      } finally {
        pollInFlight = false;
      }
    },
    async cancel() {
      await act("cancel", async () => ({
        connection: current.view?.connection ?? NO_CONNECTION,
        pending: (await cancelDockerConnection()).pending,
      }));
    },
    async disconnect() {
      await act("disconnect", async () => ({
        connection: await disconnectDockerConnection(),
        pending: null,
      }));
    },
  };
}
