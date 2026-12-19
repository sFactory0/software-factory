"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import type { DockerCreditBalance, DockerUsage } from "@dashboard/types";
import { ExternalLink, RefreshCw } from "lucide-react";
import { billingPeriod, billingUpdatedAt } from "@/lib/billing";
import { DockerUsageController } from "@/lib/docker-usage";
import { formatUsdCost } from "@/lib/format";

function formatUsageAmount(value: number | null | undefined, currency: string | null | undefined): string | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const label = currency?.trim();
  if (!label) return null;
  if (label.toUpperCase() === "USD") return formatUsdCost(value);
  const formatted = value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${formatted} ${label}`;
}

function UsageAmount({ value, currency }: { value: number | null | undefined; currency: string | null | undefined }) {
  const formatted = formatUsageAmount(value, currency);
  if (formatted === null) return <span className="text-sm">Unavailable</span>;
  return <span className="font-mono text-xl font-semibold tabular-nums text-ink">{formatted}</span>;
}

function formatValidDates(
  values: Array<string | null | undefined>,
  format: (...dates: string[]) => string,
): string | null {
  if (values.some((value) => !value || !Number.isFinite(Date.parse(value)))) return null;
  try {
    return format(...(values as string[]));
  } catch {
    return null;
  }
}

function billingCycleLabel(start: string | null, end: string | null): string | null {
  return formatValidDates([start, end], billingPeriod);
}

function updatedAtLabel(timestamp: string | null | undefined): string | null {
  return formatValidDates([timestamp], billingUpdatedAt);
}

function CreditBalances({ balances }: { balances: DockerCreditBalance[] }) {
  if (balances.length === 0) return <span className="text-sm">Unavailable</span>;
  if (balances.length === 1) {
    return <UsageAmount value={balances[0].remaining} currency={balances[0].currency} />;
  }
  return (
    <ul className="space-y-1">
      {balances.map((balance, index) => (
        <li
          key={`${balance.balance_key ?? balance.name ?? "credit"}-${index}`}
          className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 font-mono text-sm font-semibold tabular-nums text-ink"
        >
          <span className="font-sans text-muted">{balance.name ?? balance.balance_key ?? "Credit"}</span>
          <UsageAmount value={balance.remaining} currency={balance.currency} />
        </li>
      ))}
    </ul>
  );
}

export function DockerUsageView({ usage, loading, error, onRefresh }: {
  usage: DockerUsage | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}) {
  if (usage && !usage.connected) return null;
  if (!usage && !error) return null;
  const data = usage?.data ?? null;
  const message = error ?? usage?.error ?? null;
  const stale = Boolean(data && (error || usage?.error));
  const account = usage?.account_name?.trim() || null;
  const cycle = data ? billingCycleLabel(data.period_start, data.period_end) : null;
  const updated = updatedAtLabel(usage?.refreshed_at);

  return (
    <section aria-label="Docker Cloud usage" aria-busy={loading} className="rounded-xl border border-hairline bg-surface-soft p-4 space-y-3 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">Docker Cloud usage</h2>
        <div className="flex flex-wrap items-center gap-3">
          <a
            href="https://sandboxes.docker.com/usage"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
          >
            Verify in Docker billing <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </a>
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-card disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            {loading ? "Refreshing usage…" : "Refresh usage"}
          </button>
        </div>
      </div>
      {usage?.connected && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="min-w-0">
            <h3 className="font-semibold text-ink break-words">{account ?? "Docker account"}</h3>
            {account && <p className="text-muted">Docker account</p>}
          </div>
          {stale && <span className="font-semibold text-warning">Stale · last successful values</span>}
        </div>
      )}
      <p className="text-xs text-muted">
        Usage and credits come directly from Docker&apos;s billing API and may be delayed.
        Covers the whole Docker account, including activity outside Software Factory.
      </p>
      <p className="text-[11px] text-muted">
        Missing figures show as Unavailable. Compute credit balances are shown separately as Docker reports them; they are
        separate from inference credits.
      </p>
      <div aria-live="polite">
        {!data && !message && (
          <p className="text-xs text-muted">
            {loading ? "Loading Docker Cloud usage…" : "No Docker Cloud usage has been refreshed yet. Click Refresh usage."}
          </p>
        )}
        {message && <p role="alert" className="text-xs text-warning">{message}</p>}
      </div>
      {data && (
        <article className="rounded-xl border border-hairline bg-surface-card p-4 space-y-3">
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
            <div>
              <dt className="text-xs text-muted">Recorded usage</dt>
              <dd className="mt-1">
                <UsageAmount value={data.recorded_usage} currency={data.currency} />
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Credits applied</dt>
              <dd className="mt-1">
                <UsageAmount value={data.credits_applied} currency={data.currency} />
              </dd>
            </div>
            <div className="col-span-2 sm:col-span-1">
              <dt className="text-xs text-muted">Available compute balance</dt>
              <dd className="mt-1">
                <CreditBalances balances={data.credit_balances} />
              </dd>
            </div>
          </dl>
          <p className="text-[11px] text-muted">
            {cycle ? `${cycle} · Usage recorded so far` : "Billing cycle unavailable · Usage recorded so far"}
          </p>
          <p className="text-[11px] text-muted">
            {updated
              ? `Last updated ${updated}`
              : usage?.refreshed_at
                ? "Last updated unavailable"
                : "No successful Docker billing lookup yet"}
          </p>
        </article>
      )}
    </section>
  );
}

export function DockerUsageCard() {
  const [controller] = useState(() => new DockerUsageController());
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);

  useEffect(() => {
    void controller.mount();
    return () => controller.dispose();
  }, [controller]);

  return <DockerUsageView usage={state.usage} loading={state.loading} error={state.error} onRefresh={() => void controller.refresh()} />;
}
