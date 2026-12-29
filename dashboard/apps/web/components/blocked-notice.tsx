"use client";

import { Fragment } from "react";
import Link from "next/link";
import { useBlockedEntries } from "@/hooks/use-setup-checklist";
import type { ChecklistEntry } from "@/lib/dashboard/setup-checklist";

/**
 * Says why a feature is unavailable and links to where each blocking item is fixed (ADR 0130, decision 13).
 * Renders nothing while the feature works, or while the facts it depends on are still loading.
 */
export function BlockedNotice({ featureId, className = "" }: { featureId: string; className?: string }) {
  const blockers = useBlockedEntries(featureId);
  if (blockers.length === 0) return null;
  const reason = blockers.map((entry) => entry.message).join(" ");
  const actions = blockers.reduce<ChecklistEntry["action"][]>((list, entry) => {
    if (!list.some((action) => action.label === entry.action.label && action.href === entry.action.href)) {
      list.push(entry.action);
    }
    return list;
  }, []);
  return (
    <p role="status" data-blocked-feature={featureId} className={`text-xs text-error break-words ${className}`}>
      {reason}{" "}
      {actions.map((action, index) => (
        <Fragment key={`${action.href}-${action.label}`}>
          {index > 0 ? " " : null}
          <Link href={action.href} className="text-primary hover:underline whitespace-nowrap">
            {action.label}
          </Link>
        </Fragment>
      ))}
    </p>
  );
}
