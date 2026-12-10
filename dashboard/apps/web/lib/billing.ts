import {
  BillingSummaryResponseSchema,
  type BillingSummaryResponse,
  type WorkspaceBillingUsage,
} from "@dashboard/types";

export const PROFILE_USAGE_ACCEPTANCE_THRESHOLD_USD = 25;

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

/** Pick the least-used configured Modal Profile, keeping workspace boundaries intact. */
export function lowestUsageProfile(
  summary: BillingSummaryResponse | null,
  profiles: string[],
  activeProfile: string,
): { profile: string; usage: WorkspaceBillingUsage } | null {
  if (!summary || profiles.length === 0) return null;
  const candidates = summary.workspaces.flatMap((usage, workspaceIndex) => {
    if (typeof usage.metered_cost_usd !== "number") return [];
    const members = profiles.filter((profile) => usage.profiles.includes(profile));
    if (members.length === 0) return [];
    return [{
      usage,
      profile: members.includes(activeProfile) ? activeProfile : members[0],
      hasActive: usage.profiles.includes(activeProfile),
      profileIndex: Math.min(...members.map((profile) => profiles.indexOf(profile))),
      workspaceIndex,
    }];
  });
  candidates.sort((left, right) =>
    left.usage.metered_cost_usd! - right.usage.metered_cost_usd! ||
    Number(right.hasActive) - Number(left.hasActive) ||
    left.profileIndex - right.profileIndex ||
    left.workspaceIndex - right.workspaceIndex,
  );
  const winner = candidates[0];
  return winner ? { profile: winner.profile, usage: winner.usage } : null;
}

/** Resolve a profile's workspace from All Profiles first, then its own summary. */
export function recordedUsageForProfile(
  profile: string,
  allProfiles: BillingSummaryResponse | null,
  profileSummary: BillingSummaryResponse | null,
): WorkspaceBillingUsage | null {
  return allProfiles?.workspaces.find((workspace) => workspace.profiles.includes(profile)) ??
    profileSummary?.workspaces.find((workspace) => workspace.profiles.includes(profile)) ?? null;
}

export function isProfileUsageOverThreshold(usage: WorkspaceBillingUsage | null): boolean {
  return typeof usage?.metered_cost_usd === "number" &&
    usage.metered_cost_usd > PROFILE_USAGE_ACCEPTANCE_THRESHOLD_USD;
}

export function canLaunchWithProfileUsage(
  overLimit: boolean,
  accepted: boolean,
  submitting: boolean,
  launchBlocked: boolean,
  reviewedSignIns: boolean,
): boolean {
  return !submitting && !launchBlocked && reviewedSignIns && (!overLimit || accepted);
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
