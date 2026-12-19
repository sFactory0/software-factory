import { DockerUsageSchema, type DockerUsage } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

export const DOCKER_USAGE_PATH = "/api/docker-usage";

async function request(path: string, init: RequestInit = {}): Promise<DockerUsage> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DockerUsageSchema.parse(await response.json());
}

/** Read the saved Docker Cloud usage snapshot; this never contacts Docker. */
export function loadDockerUsage(signal?: AbortSignal): Promise<DockerUsage> {
  return request(DOCKER_USAGE_PATH, { signal });
}

/** Ask the Factory Host to refresh Docker Cloud usage from Docker's billing API. */
export function refreshDockerUsage(): Promise<DockerUsage> {
  return request(`${DOCKER_USAGE_PATH}/refresh`, { method: "POST" });
}

export interface DockerUsageState {
  usage: DockerUsage | null;
  loading: boolean;
  error: string | null;
}

/** Owns the card's saved read and explicit refresh, ignoring results after abort or disposal. */
export class DockerUsageController {
  private state: DockerUsageState = { usage: null, loading: true, error: null };
  private listeners = new Set<() => void>();
  private abort: AbortController | null = null;
  private sequence = 0;

  constructor(
    private load: (signal?: AbortSignal) => Promise<DockerUsage> = loadDockerUsage,
    private reload: () => Promise<DockerUsage> = refreshDockerUsage,
  ) {}

  getSnapshot = (): DockerUsageState => this.state;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private publish(patch: Partial<DockerUsageState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  mount = async () => {
    const sequence = ++this.sequence;
    this.abort?.abort();
    const abort = new AbortController();
    this.abort = abort;
    this.publish({ loading: true, error: null });
    try {
      const usage = await this.load(abort.signal);
      if (sequence !== this.sequence || abort.signal.aborted) return;
      this.publish({ usage, error: null, loading: false });
    } catch (err) {
      if (sequence !== this.sequence || abort.signal.aborted) return;
      this.publish({
        error: err instanceof Error ? err.message : "Docker Cloud usage could not be read.",
        loading: false,
      });
    }
  };

  refresh = async () => {
    const sequence = ++this.sequence;
    this.abort?.abort();
    this.abort = null;
    this.publish({ loading: true, error: null });
    try {
      const usage = await this.reload();
      if (sequence !== this.sequence) return;
      this.publish({ usage, error: null, loading: false });
    } catch (err) {
      if (sequence !== this.sequence) return;
      this.publish({
        error: err instanceof Error ? err.message : "Docker Cloud usage refresh failed.",
        loading: false,
      });
    }
  };

  dispose = () => {
    ++this.sequence;
    this.abort?.abort();
    this.abort = null;
  };
}
