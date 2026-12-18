import { z } from "zod";
import { DOCKER_LOGIN_PATH, DOCKER_UNAVAILABLE_MESSAGE, DockerRequestError } from "@/lib/docker-connection";

/**
 * Publishing the Development Sandbox environment image to the signed-in Docker Hub account (ADR 0210). The Factory
 * Host copies the image and saves the repository; this client only reads the job, the saved link, and whether that
 * link serves this revision's image.
 */
export const DOCKER_PUBLISH_PATH = `${DOCKER_LOGIN_PATH}/publish`;

const JobSchema = z.object({
  state: z.enum(["idle", "running", "ready", "failed"]),
  phase: z.string(),
  lines: z.array(z.string()),
  error: z.string().nullable(),
});
export type DockerPublishJob = z.infer<typeof JobSchema>;

export const DockerPublishViewSchema = z.object({
  job: JobSchema,
  repository: z.string().nullable(),
  suggested: z.string().nullable(),
  tag: z.string(),
  current: z.boolean().nullable(),
});
export type DockerPublishView = z.infer<typeof DockerPublishViewSchema>;

/** A refused start carries the one step the operator must complete; the backend writes it without any token. */
export class DockerPublishRefused extends Error {
  constructor(message: string) {
    super(message);
    this.name = "DockerPublishRefused";
  }
}

async function request(path: string, init: RequestInit = {}): Promise<unknown> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (response.status === 422) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new DockerPublishRefused(typeof body?.detail === "string" ? body.detail : "Sign in with Docker first.");
  }
  if (!response.ok) throw new DockerRequestError(response.status);
  return response.json();
}

export async function loadDockerPublish(signal?: AbortSignal): Promise<DockerPublishView> {
  return DockerPublishViewSchema.parse(await request(DOCKER_PUBLISH_PATH, { signal }));
}

/** Starts one publication on the Factory Host; the returned view shows it as running. */
export async function startDockerPublish(): Promise<DockerPublishView> {
  return DockerPublishViewSchema.parse(await request(DOCKER_PUBLISH_PATH, { method: "POST" }));
}

/** Fixed text for a failed status read or start; a refused start shows the step it names. */
export function dockerPublishFailure(err: unknown): string {
  if (err instanceof DockerPublishRefused) return err.message;
  if (err instanceof DockerRequestError && err.status === 409) return "An image publication is already running.";
  if (err instanceof DockerRequestError && err.status === 503) return DOCKER_UNAVAILABLE_MESSAGE;
  return "The sandbox image could not be published. Retry.";
}

export interface DockerPublishSnapshot {
  /** Null until the first status read answers. */
  view: DockerPublishView | null;
  busy: boolean;
  error: string;
}

export interface DockerPublishClient {
  snapshot(): DockerPublishSnapshot;
  subscribe(listener: () => void): () => void;
  load(signal?: AbortSignal): Promise<void>;
  start(): Promise<void>;
  poll(): Promise<void>;
}

/**
 * The publication card's state: one snapshot and one method per request. Busy is owned by `start` alone, so a status
 * poll that finishes late can never leave the button stuck.
 */
export function createDockerPublish(): DockerPublishClient {
  let current: DockerPublishSnapshot = { view: null, busy: false, error: "" };
  const listeners = new Set<() => void>();

  function set(patch: Partial<DockerPublishSnapshot>) {
    current = { ...current, ...patch };
    for (const listener of listeners) listener();
  }

  async function read(signal?: AbortSignal) {
    try {
      const view = await loadDockerPublish(signal);
      if (!signal?.aborted) set({ view, error: "" });
    } catch {
      if (!signal?.aborted) set({ error: "The sandbox image status could not be read." });
    }
  }

  return {
    snapshot: () => current,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    load: (signal) => read(signal),
    poll: () => read(),
    async start() {
      set({ busy: true, error: "" });
      try {
        set({ view: await startDockerPublish() });
      } catch (err) {
        set({ error: dockerPublishFailure(err) });
      } finally {
        set({ busy: false });
      }
    },
  };
}

/** The Docker Hub page for a saved `docker.io/<account>/<repository>` reference, or null when it is not one. */
export function dockerHubUrl(repository: string): string | null {
  const path = repository.replace(/^docker\.io\//, "");
  return /^[a-z0-9._-]+\/[a-z0-9._-]+$/.test(path) ? `https://hub.docker.com/r/${path}` : null;
}
