"use client";

import Link from "next/link";
import { ListChecks } from "lucide-react";
import { useSetupChecklist } from "@/hooks/use-setup-checklist";

/**
 * The Setup Checklist at the top of the Setup page (ADR 0130, decision 13): what is still missing and
 * which features each missing item blocks. Informational only; it renders nothing while the
 * facts are loading or when nothing is missing, and never gets in the way of the page.
 */
export function SetupChecklist() {
  const entries = useSetupChecklist();
  if (entries.length === 0) return null;

  return (
    <section
      id="setup-checklist"
      aria-labelledby="setup-checklist-title"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-3"
    >
      <div className="flex items-center gap-2">
        <ListChecks className="w-4 h-4 text-primary" aria-hidden="true" />
        <h2 id="setup-checklist-title" className="text-base font-semibold text-ink">
          Setup Checklist
        </h2>
        <span className="text-xs text-muted">
          {entries.length} {entries.length === 1 ? "item" : "items"} to set up
        </span>
      </div>
      <ul className="divide-y divide-hairline">
        {entries.map((entry) => (
          <li key={entry.id} className="py-2.5 first:pt-0 last:pb-0 space-y-1" data-checklist-item={entry.id}>
            <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1 sm:gap-3">
              <p className="text-sm font-medium text-ink">{entry.title}</p>
              <Link href={entry.action.href} className="text-xs sm:text-sm text-primary hover:underline shrink-0">
                {entry.action.label}
              </Link>
            </div>
            <p className="text-xs sm:text-sm text-muted">{entry.message}</p>
            <p className="text-xs text-muted">
              Affects: <span className="text-ink">{entry.blocks.map((feature) => feature.label).join(", ")}</span>
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
