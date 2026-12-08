"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import type { BillingSummaryResponse, WorkspaceBillingUsage } from "@dashboard/types";
import { ExternalLink, RefreshCw } from "lucide-react";
import { BillingSummaryController, billingPeriod, billingUpdatedAt } from "@/lib/billing";
import { formatUsdCost } from "@/lib/format";

function UsageCard({ entry }: { entry: WorkspaceBillingUsage }) {
  return (
    <article className="rounded-xl border border-hairline bg-surface-card p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="min-w-0">
          <h3 className="font-semibold text-ink break-words">{entry.workspace_name ?? "Workspace unavailable"}</h3>
          <p className="text-muted break-words">Modal Profiles: {entry.profiles.join(", ")}</p>
        </div>
        {entry.stale && <span className="font-semibold text-warning">Stale · last successful values</span>}
      </div>
      <dl className="grid grid-cols-2 gap-4">
        <div>
          <dt className="text-xs text-muted">Recorded usage</dt>
          <dd className="mt-1 font-mono text-xl font-semibold tabular-nums text-ink">
            {entry.metered_cost_usd === null ? <span className="text-sm">Unavailable</span> : formatUsdCost(entry.metered_cost_usd)}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted">Credits applied</dt>
          <dd className="mt-1 font-mono text-xl font-semibold tabular-nums text-ink">
            {entry.credits_applied_usd === null ? <span className="text-sm">Unavailable</span> : formatUsdCost(entry.credits_applied_usd)}
          </dd>
        </div>
      </dl>
      <p className="text-[11px] text-muted">{billingPeriod(entry.cycle_start, entry.cycle_end)} · Usage recorded so far</p>
      <p className="text-[11px] text-muted">
        {entry.fetched_at ? `Last updated ${billingUpdatedAt(entry.fetched_at)}` : "No successful billing lookup yet"}
      </p>
      {entry.error && <p role="alert" className="text-xs text-warning">{entry.error}</p>}
    </article>
  );
}

export function MonthlyCreditsView({ data, loading, error, onRefresh }: {
  data: BillingSummaryResponse | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}) {
  return (
    <section aria-label="Modal Workspace usage" aria-busy={loading} className="rounded-xl border border-hairline bg-surface-soft p-4 space-y-3 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">Modal Workspace usage</h2>
        <div className="flex flex-wrap items-center gap-3">
          <a href="https://modal.com/settings/usage" target="_blank" rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
            Verify in Modal billing <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </a>
          <button type="button" disabled={loading} onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-card disabled:opacity-50">
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            {loading ? "Refreshing usage…" : "Refresh usage"}
          </button>
        </div>
      </div>
      <p className="text-xs text-muted">
        Usage and applied credits come directly from Modal&apos;s billing API and may be delayed.
        Remaining credits are unavailable because Modal does not expose the remaining credit balance through this API.
      </p>
      <p className="text-[11px] text-muted">
        Covers the whole Modal Workspace, including other apps and environments. Only the Credits adjustment is shown;
        separate storage and network allowances are not included.
      </p>
      <div aria-live="polite">
        {!data && <p className="text-xs text-muted">{loading ? "Loading Modal usage…" : "Modal usage unavailable"}</p>}
        {error && <p role="alert" className="text-xs text-warning">{error}</p>}
      </div>
      {data && <div className="grid gap-3 lg:grid-cols-2">
        {data.workspaces.map((entry) => <UsageCard key={entry.workspace_name ?? `profile:${entry.profiles.join(",")}`} entry={entry} />)}
        {data.workspaces.length === 0 && <p className="text-xs text-muted">No Modal Workspaces available</p>}
      </div>}
    </section>
  );
}

function ProfileMonthlyCredits({ profile }: { profile: string }) {
  const [controller] = useState(() => new BillingSummaryController(profile));
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);
  useEffect(() => {
    void controller.refresh();
    return () => controller.dispose();
  }, [controller]);
  return <MonthlyCreditsView {...state} onRefresh={() => void controller.refresh()} />;
}

export function MonthlyCredits({ profile }: { profile: string }) {
  return <ProfileMonthlyCredits key={profile} profile={profile} />;
}
