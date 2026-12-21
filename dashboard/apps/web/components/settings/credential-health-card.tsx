"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import type { CredentialHealthItem, CredentialHealthReport } from "@dashboard/types";
import { RefreshCw } from "lucide-react";
import { quietButton } from "./connection-fields";
import { CredentialHealthController, type CredentialHealthState } from "@/lib/dashboard/credential-health";

const STATE_TEXT: Record<CredentialHealthItem["state"], string> = {
  set: "Set",
  unset: "Unset",
  pinned: "Pinned",
  unpinned: "Not pinned",
  unknown: "Unknown",
};

const ORIGIN_TEXT: Record<NonNullable<CredentialHealthItem["origin"]>, string> = {
  saved: "saved in Factory Settings",
  environment: "from the process environment",
  dashboard: "delivered by the Factory Dashboard",
  default: "default",
  derived: "derived from the App Base Domain",
};

const PROBE_TEXT: Record<NonNullable<CredentialHealthItem["probe"]>, string> = {
  "not-run": "not checked yet; Refresh checks it",
  accepted: "accepted by the Resource Plane",
  rejected: "rejected by the Resource Plane",
  unreachable: "the Resource Plane could not be reached",
  "not-checked": "not checked: no admin token or Resource Plane domain to call with",
};

/** One line of the panel: the state, then where a set value came from, then the admin token's check. */
export function credentialHealthText(item: CredentialHealthItem): string {
  const parts = [STATE_TEXT[item.state]];
  if (item.origin) parts.push(ORIGIN_TEXT[item.origin]);
  if (item.probe) parts.push(PROBE_TEXT[item.probe]);
  return parts.join(" · ");
}

function groupItems(items: CredentialHealthItem[]): Array<{ group: string; items: CredentialHealthItem[] }> {
  const groups: Array<{ group: string; items: CredentialHealthItem[] }> = [];
  for (const item of items) {
    const existing = groups.find((group) => group.group === item.group);
    if (existing) existing.items.push(item);
    else groups.push({ group: item.group, items: [item] });
  }
  return groups;
}

function summary(report: CredentialHealthReport): string {
  const attention =
    report.needs_attention === 0 ? "Nothing needs attention." : `${report.needs_attention} item(s) need attention.`;
  return report.probe_run ? attention : `${attention} The admin token has not been checked on this page.`;
}

export function CredentialHealthView({
  status,
  report,
  onRefresh,
}: {
  status: CredentialHealthState["status"];
  report: CredentialHealthReport | null;
  onRefresh: () => void;
}) {
  const busy = status === "loading" || status === "refreshing";
  return (
    <section
      id="settings-credential-health"
      aria-label="Credential health"
      aria-busy={busy}
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="text-base font-semibold text-ink">Credential health</h4>
          <p className="text-xs sm:text-sm text-muted">
            Status only: each credential name is shown as set, unset, or pinned, with where a set value came from. No value,
            masked hint, or host .env line is shown. Refresh is the only action that contacts the Resource Plane, and it
            checks the admin token once.
          </p>
        </div>
        <button type="button" disabled={busy} onClick={onRefresh} className={`${quietButton} gap-1.5`}>
          <RefreshCw className={`h-3.5 w-3.5 ${status === "refreshing" ? "animate-spin" : ""}`} aria-hidden="true" />
          {status === "refreshing" ? "Refreshing…" : "Refresh"}
        </button>
      </div>
      <div aria-live="polite" className="space-y-2 text-xs sm:text-sm">
        {!report && (status === "idle" || status === "loading") && <p className="text-muted">Loading credential status…</p>}
        {status === "failed" && (
          <p role="alert" className="text-error">
            The credential status could not be read from the Factory Backend.{" "}
            {report ? "The last status read is shown below." : "Try Refresh again."}
          </p>
        )}
      </div>
      {report && (
        <div className="space-y-4">
          <p className="text-xs sm:text-sm text-muted">{summary(report)}</p>
          {groupItems(report.items).map((group) => (
            <div key={group.group} className="space-y-1">
              <h5 className="text-xs font-semibold text-ink">{group.group}</h5>
              <ul className="space-y-1">
                {group.items.map((item) => (
                  <li
                    key={item.label}
                    className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-hairline py-1.5 last:border-b-0"
                  >
                    <span className="font-mono text-xs break-all text-ink">{item.label}</span>
                    <span className={`text-xs ${item.ok ? "text-muted" : "text-warning"}`}>{credentialHealthText(item)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function CredentialHealthCard() {
  const [controller] = useState(() => new CredentialHealthController());
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);

  useEffect(() => {
    void controller.mount();
    return () => controller.dispose();
  }, [controller]);

  return (
    <CredentialHealthView status={state.status} report={state.report} onRefresh={() => void controller.refresh()} />
  );
}
