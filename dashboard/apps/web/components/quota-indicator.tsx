"use client";

import Link from "next/link";
import { useQuotas } from "./quota-provider";
import { formatDate } from "@/lib/format";

export function QuotaIndicator() {
  const { state, error } = useQuotas();
  const run = state?.last_run;
  const failed = error || state?.profiles.some((profile) => profile.error) || run?.status === "error" || run?.status === "partial";
  const numbers = state?.profiles.flatMap((p) => p.quota ? [p.quota.five_hour.remaining_pct] : []) ?? [];
  return (
    <Link href="/quotas" className="inline-flex items-center gap-1.5 rounded-lg border border-hairline px-2 py-1.5 text-xs text-muted"
      title={error ?? `Last quota run: ${run ? formatDate(run.started_at) : "Never"}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${failed ? "bg-danger" : state?.enabled ? "bg-success" : "bg-muted-soft"}`} />
      {error ? "Quotas unavailable" : state?.active_run ? "Checking quotas…" : failed ? "Quota error" : state?.enabled === false ? "Quota refresher paused" : "Quotas"}
      {numbers.length > 0 && <span>{Math.min(...numbers).toFixed(0)}%</span>}
      {run && <span className="hidden xl:inline">· {formatDate(run.started_at)}</span>}
    </Link>
  );
}
