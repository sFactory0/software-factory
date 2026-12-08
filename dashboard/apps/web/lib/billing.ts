import { BillingSummaryResponseSchema, type BillingSummaryResponse } from "@dashboard/types";

type BillingState = {
  data: BillingSummaryResponse | null;
  loading: boolean;
  error: string | null;
};

const CACHE = new Map<string, BillingSummaryResponse>();
const LOAD_ERROR = "Billing unavailable. Try Refresh or check your Modal billing access.";

function currentMonth(data: BillingSummaryResponse | undefined | null, now: Date) {
  return data?.cycle_start.slice(0, 7) === now.toISOString().slice(0, 7) ? data : null;
}

export function billingPeriod(start: string, end: string): string {
  const format = new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  });
  // The API's end is exclusive; display the last included calendar date.
  return `${format.format(new Date(start))} – ${format.format(new Date(Date.parse(end) - 1))} · UTC`;
}

export function billingUpdatedAt(timestamp: string): string {
  return `${new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }).format(new Date(timestamp))} UTC`;
}

/** Owns one profile selection's requests; polling elsewhere cannot refresh billing. */
export class BillingSummaryController {
  private state: BillingState;
  private listeners = new Set<() => void>();
  private sequence = 0;
  private abort: AbortController | null = null;

  constructor(
    private profile: string,
    private fetchImpl: typeof fetch = globalThis.fetch.bind(globalThis),
    private now: () => Date = () => new Date(),
  ) {
    this.state = { data: currentMonth(CACHE.get(profile), now()), loading: false, error: null };
  }

  getSnapshot = (): BillingState => this.state;

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private publish(state: BillingState) {
    this.state = state;
    this.listeners.forEach((listener) => listener());
  }

  refresh = async () => {
    const sequence = ++this.sequence;
    this.abort?.abort();
    const abort = new AbortController();
    this.abort = abort;
    this.publish({ data: currentMonth(this.state.data, this.now()), loading: true, error: null });
    try {
      const params = new URLSearchParams({ profile: this.profile });
      const response = await this.fetchImpl(`/api/billing/summary?${params}`, {
        cache: "no-store", signal: abort.signal,
      });
      if (!response.ok) throw new Error(LOAD_ERROR);
      const data = BillingSummaryResponseSchema.parse(await response.json());
      if (sequence !== this.sequence) return;
      if (!currentMonth(data, this.now())) throw new Error(LOAD_ERROR);
      CACHE.set(this.profile, data);
      this.publish({ data, loading: false, error: null });
    } catch {
      if (sequence !== this.sequence) return;
      const previous = currentMonth(this.state.data, this.now());
      const data = previous ? {
        ...previous,
        workspaces: previous.workspaces.map((workspace) => ({
          ...workspace,
          stale: workspace.metered_cost_usd !== null || workspace.credits_applied_usd !== null,
          error: LOAD_ERROR,
        })),
      } : null;
      if (data) CACHE.set(this.profile, data);
      else CACHE.delete(this.profile);
      this.publish({ data, loading: false, error: LOAD_ERROR });
    }
  };

  dispose = () => {
    ++this.sequence;
    this.abort?.abort();
  };
}
