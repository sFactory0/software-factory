"use client";

import { useCallback, useEffect, useState } from "react";
import type { VercelUsage } from "@dashboard/types";
import { vercelApi } from "@/lib/vercel";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

const money = (value: number | null | undefined, currency: string | null | undefined) => {
  if (typeof value !== "number") return "—";
  const formatted = value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency ? `${formatted} ${currency}` : formatted;
};

const instant = (value: string | null | undefined) => {
  if (!value) return "Never";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
};

/**
 * Vercel account/team usage (ADR 0199 decision 3). Mounting reads only the saved
 * Factory snapshot; clicking Refresh is the only path that contacts Vercel.
 */
export function VercelUsageCard() {
  const [usage, setUsage] = useState<VercelUsage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    vercelApi.usage(controller.signal).then(
      (next) => setUsage(next),
      (err) => {
        if (!controller.signal.aborted) setError(message(err, "Saved Vercel usage could not be read"));
      },
    );
    return () => controller.abort();
  }, []);

  const refresh = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      setUsage(await vercelApi.refreshUsage());
    } catch (err) {
      setError(message(err, "Vercel usage refresh failed"));
    } finally {
      setBusy(false);
    }
  }, []);

  const summary = usage?.data;
  const currency = summary?.currency;
  const billed = summary?.billed;
  const effective = summary?.effective;
  const row = (label: string, key: string) => (
    <tr key={key}>
      <th scope="row" className="py-1 pr-3 text-left font-normal text-muted">{label}</th>
      <td className="py-1 pr-3 text-right tabular-nums">{money(billed?.[key], currency)}</td>
      <td className="py-1 text-right tabular-nums">{money(effective?.[key], currency)}</td>
    </tr>
  );

  return (
    <div className="rounded-xl border border-hairline bg-surface-card p-3 sm:p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-lg font-semibold">Vercel usage</h3>
          <p className="text-xs text-muted">
            Saved account/team billing records. This is not a live quota counter.
          </p>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => void refresh()}
          className="rounded-lg border border-hairline px-3 py-1.5 text-sm disabled:opacity-50"
        >
          {busy ? "Refreshing…" : "Refresh usage"}
        </button>
      </div>

      {error && <p role="alert" className="rounded-lg border border-error p-2 text-sm text-error break-words">{error}</p>}
      {usage?.error && !error && (
        <p role="alert" className="rounded-lg border border-error p-2 text-sm text-error break-words">
          {usage.error}
        </p>
      )}

      <p className="text-xs text-muted">
        {usage?.scope_label ? `${usage.scope_label} · ` : ""}
        {summary?.period_start && summary?.period_end
          ? `${summary.period_start.slice(0, 10)} to ${summary.period_end.slice(0, 10)} · `
          : ""}
        Last successful refresh: {instant(usage?.refreshed_at)}
      </p>

      {!usage?.available || !summary?.available ? (
        <p className="text-sm text-muted">
          No Vercel usage has been refreshed yet. Missing data is shown as unavailable, never as zero.
        </p>
      ) : (
        <div className="space-y-3">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-muted">
                  <th className="py-1 pr-3 text-left font-medium">Category</th>
                  <th className="py-1 pr-3 text-right font-medium">Billed</th>
                  <th className="py-1 text-right font-medium">Effective</th>
                </tr>
              </thead>
              <tbody>
                {row("Usage", "usage")}
                {row("Credits", "credit")}
                {row("Purchases", "purchase")}
                {row("Adjustments", "adjustment")}
                {row("Tax", "tax")}
              </tbody>
            </table>
          </div>

          {summary.services.length > 0 && (
            <div>
              <h4 className="text-sm font-medium">Usage by service</h4>
              <ul className="mt-1 space-y-1 text-sm">
                {summary.services.slice(0, 8).map((service) => (
                  <li key={service.name} className="flex justify-between gap-3">
                    <span className="truncate text-muted">{service.name}</span>
                    <span className="shrink-0 tabular-nums">
                      {money(service.effective, currency)}
                      {service.quantity != null && service.unit ? ` · ${service.quantity} ${service.unit}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {summary.commitments.length > 0 && (
            <div>
              <h4 className="text-sm font-medium">Commitments</h4>
              <ul className="mt-1 space-y-1 text-sm">
                {summary.commitments.map((commitment, index) => (
                  <li key={`${commitment.type || "commitment"}-${index}`} className="flex justify-between gap-3">
                    <span className="truncate text-muted">{commitment.description || commitment.type || "Commitment"}</span>
                    <span className="shrink-0 tabular-nums">
                      {commitment.cost != null
                        ? money(commitment.cost, currency)
                        : commitment.quantity != null
                          ? `${commitment.quantity} ${commitment.unit || ""}`.trim()
                          : "—"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {usage?.attempted_at && usage?.error && (
        <p className="text-xs text-muted">Latest attempt: {instant(usage.attempted_at)}</p>
      )}
    </div>
  );
}
