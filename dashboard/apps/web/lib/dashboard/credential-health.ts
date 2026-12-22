import { CredentialHealthReportSchema, type CredentialHealthReport } from "@dashboard/types";

/** The status-only credential health panel (ADR 0227). Reading is local; only Refresh reaches the Resource Plane. */
export const CREDENTIAL_HEALTH_PATH = "/api/host-config/credential-health";

export interface CredentialHealthState {
  /** `idle` before mount; `loading` while the saved status is read; `refreshing` during the explicit Refresh. */
  status: "idle" | "loading" | "ready" | "refreshing" | "failed";
  /** The last report read successfully. A later failure keeps it, so the operator sees the last status read. */
  report: CredentialHealthReport | null;
}

type Listener = () => void;

/**
 * Holds the panel's state. `mount` reads the saved status and never contacts the Resource Plane; `refresh` is the only
 * call that does, and nothing calls it on a timer, on a save, or on a retry (ADR 0199, decision 1).
 */
export class CredentialHealthController {
  private state: CredentialHealthState = { status: "idle", report: null };
  private readonly listeners = new Set<Listener>();
  private sequence = 0;
  private active = false;

  readonly subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  readonly getSnapshot = (): CredentialHealthState => this.state;

  mount(): Promise<void> {
    this.active = true;
    return this.request("GET", "loading");
  }

  dispose(): void {
    this.active = false;
    // A response that arrives after dispose belongs to a request this controller no longer shows.
    this.sequence += 1;
  }

  refresh(): Promise<void> {
    if (this.state.status === "loading" || this.state.status === "refreshing") return Promise.resolve();
    return this.request("POST", "refreshing");
  }

  private async request(method: "GET" | "POST", pending: "loading" | "refreshing"): Promise<void> {
    const id = ++this.sequence;
    this.set({ status: pending, report: this.state.report });
    try {
      const response =
        method === "GET"
          ? await fetch(CREDENTIAL_HEALTH_PATH, { cache: "no-store" })
          : await fetch(`${CREDENTIAL_HEALTH_PATH}/refresh`, { method, cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const report = CredentialHealthReportSchema.parse(await response.json());
      if (id === this.sequence && this.active) this.set({ status: "ready", report });
    } catch {
      // Fixed text only: a failed response body is never logged or shown, because it could echo a value.
      console.error("Credential health status could not be read.");
      if (id === this.sequence && this.active) this.set({ status: "failed", report: this.state.report });
    }
  }

  private set(next: CredentialHealthState): void {
    this.state = next;
    for (const listener of this.listeners) listener();
  }
}
