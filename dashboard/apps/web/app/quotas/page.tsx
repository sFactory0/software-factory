"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import type { QuotaWindow } from "@dashboard/types";
import { PROVIDER_TABS, providerTabHref } from "@/components/provider-tabs";
import { useQuotas } from "@/components/quota-provider";
import { useSearchQuery } from "@/components/search-query";
import { QuotaRunHistory, quotaActionLabel, quotaEntryActionLabel } from "@/components/quota-run-history";
import { QuotaSignInCards } from "@/components/sign-ins/quota-sign-in-cards";
import { formatDate } from "@/lib/format";
import { QUOTA_PROVIDER_LABELS, nextScheduledText, pingProviders, policyLine, settingChangeSummary } from "@/lib/quota-policy";

function WindowStatus({ label, quota, now, pending = false }: { label: string; quota: QuotaWindow; now: number; pending?: boolean }) {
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
    <p className="text-xs text-muted">{remaining === null ? pending ? "Ping sent; reset pending" : "No reset time reported" : remaining === 0 ? "Window ready" : `Resets in ${Math.floor(remaining / 60)}h ${remaining % 60}m`}</p>
    {quota.reset_at && <p className="text-xs text-muted">{formatDate(quota.reset_at)}</p>}
  </div>;
}

export default function QuotasPage() {
  const { state, error, busy, refreshing = false, reload, run, setHistoryPage } = useQuotas();
  const { searchQuery } = useSearchQuery();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(timer); }, []);
  const active = state?.active_run;
  const overdue = !!active && now - Date.parse(active.started_at) >= 12 * 60 * 1000;
  const disabled = busy || (!!active && !overdue);
  const query = searchQuery.toLowerCase().trim();
  const pingState = state?.policy ? pingProviders(state.policy) : { on: [], off: [] };
  const signIns = state?.profiles.filter((p) => !query || `${p.provider} ${p.profile} ${p.display_name ?? ""}`.toLowerCase().includes(query)) ?? [];

  return <div className="space-y-6">
    <section className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-6 space-y-4">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Quota Refresher</h2>
          <Link href="/settings?section=quota-refresher" className="inline-flex min-h-[44px] items-center text-sm text-primary-active underline">Change in Settings</Link>
        </div>
        <p className="text-sm text-muted">{!state ? "Loading schedule…" : state.policy ? policyLine(state.policy) : "Schedule not reported"}</p>
        {state?.policy && <>
          {pingState.on.length > 0 && <p className="text-sm text-muted">Pings on: {pingState.on.join(", ")}</p>}
          {pingState.off.length > 0 && <p className="text-sm text-muted">Pings off: {pingState.off.join(", ")}</p>}
          <p className="text-sm text-muted">Next scheduled run: {nextScheduledText(state.next_scheduled_at, now)}</p>
        </>}
        <p className="text-sm text-muted">Antigravity: Gemini 4 Hydrogen Low · Codex and Claude: an eligible Sign-in per account · OpenCode: Sign-in (shared with sandboxes)</p>
      </div>
      <p className="text-sm">Last run: {state?.last_run ? `${formatDate(state.last_run.started_at)} · ${quotaActionLabel(state.last_run.status, state?.policy)}` : "Never"}</p>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={refreshing || !reload} onClick={() => void reload?.()} className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-3 py-2.5 sm:py-2 border border-hairline bg-canvas hover:bg-surface-card rounded-lg text-sm font-medium transition-colors disabled:opacity-50">
          <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin text-primary" : ""}`} />
          <span>{refreshing ? "Refreshing…" : "Refresh"}</span>
        </button>
        <button type="button" disabled={disabled || !state} onClick={() => void run("check")} className="w-full sm:w-auto px-3 py-2.5 sm:py-2 border border-hairline rounded-lg text-sm disabled:opacity-50">Check Quotas</button>
        <button type="button" disabled={disabled || !state} onClick={() => void run("manual")} className="w-full sm:w-auto px-3 py-2.5 sm:py-2 bg-primary text-on-primary rounded-lg text-sm disabled:opacity-50">Run Refresher Now</button>
        {active && <span role="status" className="text-sm self-center text-muted">{overdue ? "Previous run did not finish. You can retry." : "Checking sign-ins…"}</span>}
      </div>
      <p className="text-xs text-muted">Manual runs bypass the no-ping period. They still honor each provider&apos;s ping setting, the unused five-hour window and at least 3% weekly quota (OpenCode also needs 3% monthly).</p>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {PROVIDER_TABS.map((tab) => <Link key={tab.id} href={providerTabHref(tab.id)} className="inline-block text-sm text-primary-active underline">Manage {tab.label} sign-ins</Link>)}
      </div>
      <p className="text-xs text-muted">Each run leases one eligible Sign-in per Provider Account for its check, and an account with none eligible is skipped and logged. Sign-ins of one account share its quota. The OpenCode Sign-in has no reserved slot: its allowance is shared with live sandboxes, and an OpenCode ping spends from it.</p>
    </section>
    {error && <p role="alert" className="text-error rounded-lg border border-error p-3 break-words">{error} Displayed observations may be out of date.</p>}
    {!state && !error && <p role="status" className="text-muted">Loading quota status…</p>}
    {state?.last_run?.error && <p role="alert" className="text-error break-words">{state.last_run.error}</p>}
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      {signIns.map((signIn) => <section key={`${signIn.provider}:${signIn.profile}`} className="border border-hairline rounded-xl bg-surface-soft p-4 space-y-4 min-w-0">
        <div><h3 className="font-semibold">{QUOTA_PROVIDER_LABELS[signIn.provider] ?? signIn.provider} · {signIn.display_name || signIn.profile}</h3>
          <p className="text-xs text-muted mt-1">{signIn.reset_pending ? "Ping sent; reset pending" : quotaEntryActionLabel(signIn, state?.policy)}</p></div>
        {signIn.error && <p role="alert" className="text-sm text-error break-words">{signIn.error}</p>}
        {signIn.quota ? <><WindowStatus label="Five-hour window" quota={signIn.quota.five_hour} now={now} pending={signIn.reset_pending} />
          <WindowStatus label="Weekly window" quota={signIn.quota.weekly} now={now} />
          {signIn.quota.monthly && <WindowStatus label="Monthly window" quota={signIn.quota.monthly} now={now} />}</> : <p className="text-sm text-muted">Quota numbers unavailable</p>}
        <div className="text-xs text-muted space-y-1"><p>Quota checked: {signIn.checked_at ? formatDate(signIn.checked_at) : "Never"}</p>
          <p>Last dummy message: {signIn.last_ping_at ? formatDate(signIn.last_ping_at) : "Never"}</p></div>
      </section>)}
    </div>
    {state && state.profiles.length === 0 && <p className="text-muted">No quota observations yet. Choose Check Quotas to fetch the current numbers.</p>}
    <QuotaSignInCards />
    <QuotaRunHistory state={state} loading={refreshing} onPageChange={setHistoryPage} />
    <section className="space-y-3" aria-labelledby="refresher-setting-history">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id="refresher-setting-history" className="font-semibold">Quota Refresher settings changes</h3>
        <p className="text-xs text-muted">Last 10 changes · Times shown in your local timezone</p>
      </div>
      <ol className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {state?.settings_history?.map((change, index) => <li key={`${change.changed_at}:${index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline p-3 text-sm">
          <time dateTime={change.changed_at}>{formatDate(change.changed_at)}</time>
          <strong className="break-words">{settingChangeSummary(change)}</strong>
        </li>)}
      </ol>
      {state && !state.settings_history?.length && <p className="text-sm text-muted">No setting changes recorded yet. Changes made before logging was introduced are unavailable.</p>}
    </section>
  </div>;
}
