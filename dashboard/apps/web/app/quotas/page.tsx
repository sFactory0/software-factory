"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import type { QuotaWindow } from "@dashboard/types";
import { useQuotas } from "@/components/quota-provider";
import { useDashboard } from "@/components/dashboard-provider";
import { formatDate } from "@/lib/format";

function WindowStatus({ label, quota, now }: { label: string; quota: QuotaWindow; now: number }) {
  const pct = Math.max(0, Math.min(100, quota.remaining_pct));
  const remaining = quota.reset_at ? Math.max(0, Math.ceil((Date.parse(quota.reset_at) - now) / 60000)) : null;
  return <div className="space-y-2">
    <div className="flex justify-between gap-2 text-sm"><span>{label}</span><strong>{quota.remaining_pct.toFixed(1)}% remaining</strong></div>
    <div
      role="progressbar"
      aria-label={`${label} remaining quota`}
      aria-valuenow={Math.round(pct)}
      aria-valuemin={0}
      aria-valuemax={100}
      className="w-full h-2.5 rounded-full bg-surface-card border border-hairline overflow-hidden"
    >
      <div
        className={`h-full rounded-full transition-all ${pct <= 10 ? "bg-error" : "bg-primary"}`}
        style={{ width: `${pct}%` }}
      />
    </div>
    <p className="text-xs text-muted">{remaining === null ? "No reset time reported" : remaining === 0 ? "Window ready" : `Resets in ${Math.floor(remaining / 60)}h ${remaining % 60}m`}</p>
    {quota.reset_at && <p className="text-xs text-muted">{formatDate(quota.reset_at)}</p>}
  </div>;
}

export default function QuotasPage() {
  const { state, error, busy, refreshing = false, reload, run, setEnabled } = useQuotas();
  const { searchQuery } = useDashboard();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(timer); }, []);
  const active = state?.active_run;
  const overdue = !!active && now - Date.parse(active.started_at) >= 12 * 60 * 1000;
  const disabled = busy || (!!active && !overdue);
  const query = searchQuery.toLowerCase().trim();
  const profiles = state?.profiles.filter((p) => !query || `${p.provider} ${p.profile}`.toLowerCase().includes(query)) ?? [];

  return <div className="space-y-6">
    <section className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-6 space-y-4">
      <div className="flex flex-wrap justify-between gap-4">
        <div className="min-w-0"><h2 className="text-lg font-semibold">Quota Refresher</h2>
          <p className="text-sm text-muted mt-1">Every 30 minutes · Quiet hours 00:00–06:00 IST · Weekly guard 3%</p>
          <p className="text-sm text-muted mt-1">Antigravity: Gemini 4 Hydrogen Low · Codex: profile B</p>
        </div>
        <label className="flex items-center gap-2 text-sm min-h-[44px] sm:min-h-0 cursor-pointer"><input type="checkbox" checked={state?.enabled ?? false}
          disabled={busy || !state} onChange={(e) => void setEnabled(e.target.checked)} />Automatic refresher enabled</label>
      </div>
      <p className="text-sm">Last run: {state?.last_run ? `${formatDate(state.last_run.started_at)} · ${state.last_run.status.replaceAll("_", " ")}` : "Never"}</p>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={refreshing || !reload} onClick={() => void reload?.()} className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-3 py-2.5 sm:py-2 border border-hairline bg-canvas hover:bg-surface-card rounded-lg text-sm font-medium transition-colors disabled:opacity-50">
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin text-primary" : ""}`} />
          <span>{refreshing ? "Refreshing…" : "Refresh"}</span>
        </button>
        <button type="button" disabled={disabled || !state} onClick={() => void run("check")} className="w-full sm:w-auto px-3 py-2.5 sm:py-2 border border-hairline rounded-lg text-sm disabled:opacity-50">Check Quotas</button>
        <button type="button" disabled={disabled || !state} onClick={() => void run("manual")} className="w-full sm:w-auto px-3 py-2.5 sm:py-2 bg-primary text-on-primary rounded-lg text-sm disabled:opacity-50">Run Refresher Now</button>
        {active && <span role="status" className="text-sm self-center text-muted">{overdue ? "Previous run did not finish. You can retry." : "Checking profiles…"}</span>}
      </div>
      <p className="text-xs text-muted">Manual runs bypass quiet hours and automatic pause. They still require an unused five-hour window and at least 3% weekly quota.</p>
      <Link href="/codex-profiles" className="inline-block text-sm text-primary-active underline">Manage Codex sign-ins</Link>
      <p className="text-xs text-muted">Codex A/C serve sandboxes. B is reserved for the refresher; profiles on the same account share quota.</p>
    </section>
    {error && <p role="alert" className="text-error rounded-lg border border-error p-3 break-words">{error} Displayed observations may be out of date.</p>}
    {!state && !error && <p role="status" className="text-muted">Loading quota status…</p>}
    {state?.last_run?.error && <p role="alert" className="text-error break-words">{state.last_run.error}</p>}
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      {profiles.map((profile) => <section key={`${profile.provider}:${profile.profile}`} className="border border-hairline rounded-xl bg-surface-soft p-4 space-y-4 min-w-0">
        <div><h3 className="font-semibold">{profile.provider === "codex" ? "Codex" : "Antigravity"} · {profile.profile}</h3>
          <p className="text-xs text-muted mt-1">{profile.action.replaceAll("_", " ")}</p></div>
        {profile.error && <p role="alert" className="text-sm text-error break-words">{profile.error}</p>}
        {profile.quota ? <><WindowStatus label="Five-hour window" quota={profile.quota.five_hour} now={now} />
          <WindowStatus label="Weekly window" quota={profile.quota.weekly} now={now} /></> : <p className="text-sm text-muted">Quota numbers unavailable</p>}
        <div className="text-xs text-muted space-y-1"><p>Quota checked: {profile.checked_at ? formatDate(profile.checked_at) : "Never"}</p>
          <p>Last dummy message: {profile.last_ping_at ? formatDate(profile.last_ping_at) : "Never"}</p></div>
      </section>)}
    </div>
    {state && state.profiles.length === 0 && <p className="text-muted">No quota observations yet. Choose Check Quotas to fetch the current numbers.</p>}
    <section className="space-y-3"><h3 className="font-semibold">Recent runs</h3>
      {state?.history.map((item) => <details key={item.id} className="rounded-lg border border-hairline p-3 text-sm">
        <summary className="cursor-pointer break-words">{formatDate(item.started_at)} · {item.source} · {item.status.replaceAll("_", " ")}</summary>
        {item.error && <p className="mt-2 text-error break-words">{item.error}</p>}
        {item.profiles.map((p) => <p className="mt-2 text-muted break-words" key={`${p.provider}:${p.profile}`}>{p.provider} · {p.profile}: {p.error ?? p.action.replaceAll("_", " ")}</p>)}
      </details>)}
    </section>
  </div>;
}
