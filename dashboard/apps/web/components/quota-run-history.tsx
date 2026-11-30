"use client";

import type { QuotaState } from "@dashboard/types";
import { formatDate } from "@/lib/format";

export function quotaActionLabel(action: string): string {
  const labels: Record<string, string> = {
    skipped_paused: "Skipped: automatic refresher paused",
    skipped_quiet_hours: "Skipped: quiet hours (00:00–06:00 IST)",
    weekly_below_3_percent: "Skipped: weekly quota below 3%",
    window_already_started: "Skipped: five-hour window already active",
    recent_ping_attempt_or_paused: "Skipped: recent ping attempt or refresher paused",
    check_only: "Quota checked; no ping sent",
    pinged: "Ping sent",
    ok: "Completed",
    partial: "Completed with errors",
    error: "Failed",
    running: "Running",
  };
  return labels[action] ?? action.replaceAll("_", " ");
}

export function QuotaRunHistory({ state, loading, onPageChange }: {
  state: QuotaState | null;
  loading: boolean;
  onPageChange: (page: number) => Promise<void>;
}) {
  const page = state?.history_page ?? 1;
  const size = state?.history_page_size ?? 20;
  const total = state?.history_total ?? 0;
  const pages = Math.max(1, Math.ceil(total / size));
  return <section className="space-y-3" aria-labelledby="recent-quota-runs">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h3 id="recent-quota-runs" className="font-semibold">Recent runs</h3>
      <p className="text-xs text-muted">Past 72 hours · 20 runs per page</p>
    </div>
    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-4" aria-busy={loading}>
      {state?.history.map((item) => <article key={item.id} className="rounded-xl border border-hairline bg-surface-soft p-4 text-sm space-y-3 min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="font-medium"><time dateTime={item.started_at}>{formatDate(item.started_at)}</time></h4>
          <span className="rounded-full bg-surface-card px-2 py-1 text-xs text-muted">{item.source === "cron" ? "Scheduled" : item.source === "check" ? "Quota check" : "Manual"}</span>
        </div>
        <p className={`font-medium break-words ${item.status === "error" || item.status === "partial" ? "text-error" : "text-ink"}`}>{quotaActionLabel(item.status)}</p>
        {item.error && <p className="text-error break-words">{item.error}</p>}
        <div className="space-y-3">
          {item.profiles.map((profile) => <div key={`${profile.provider}:${profile.profile}`} className="border-t border-hairline pt-2 space-y-1">
            <p className="font-medium capitalize">{profile.provider} · {profile.profile}</p>
            <p className={`text-xs break-words ${profile.error ? "text-error" : "text-muted"}`}>
              {profile.error ?? (profile.reset_pending ? "Ping sent; reset pending" : quotaActionLabel(profile.action))}
            </p>
            {profile.quota && <p className="text-xs text-muted">Five-hour {profile.quota.five_hour.remaining_pct.toFixed(1)}% · Weekly {profile.quota.weekly.remaining_pct.toFixed(1)}%</p>}
          </div>)}
        </div>
      </article>)}
    </div>
    {state && total === 0 && <p className="text-sm text-muted">No runs in the past 72 hours.</p>}
    {state && total > 0 && <nav aria-label="Recent runs pagination" className="flex flex-wrap items-center justify-between gap-3 text-sm">
      <p className="text-muted" aria-live="polite">Showing {(page - 1) * size + 1}–{Math.min(page * size, total)} of {total} runs · Page {page} of {pages}</p>
      <div className="flex gap-2">
        <button type="button" disabled={loading || page <= 1} onClick={() => void onPageChange(page - 1)} className="rounded-lg border border-hairline px-3 py-2 disabled:opacity-50">Previous</button>
        <button type="button" disabled={loading || page >= pages} onClick={() => void onPageChange(page + 1)} className="rounded-lg border border-hairline px-3 py-2 disabled:opacity-50">Next</button>
      </div>
    </nav>}
  </section>;
}
