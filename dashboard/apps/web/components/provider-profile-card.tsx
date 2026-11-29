"use client";

import type { ReactNode } from "react";
import type { ProviderLoginAttemptBase, ProviderProfileView } from "@dashboard/types";
import { formatDate } from "@/lib/format";

// A claim is only "In use by" a sandbox when that sandbox is verifiably running.
const OWNER_LABELS: Record<string, string> = {
  reserving: "Reserved by a launch",
  stale: "Last claimed by",
  unknown: "Recorded owner",
};

function claimNote(state: string): string {
  if (state === "reserving") {
    return "A launch reserved this profile but its sandbox does not exist yet. If that launch failed, the claim can be cleared once the time above passes.";
  }
  if (state === "stale") return "The sandbox that held this profile no longer exists, so the claim is stale and can be cleared.";
  return "";
}

export function ProviderProfileCardFrame<TAttempt extends ProviderLoginAttemptBase>({
  providerLabel,
  savingLabel,
  row,
  busy,
  onStartLogin,
  renderPending,
  footer,
}: {
  providerLabel: string;
  savingLabel: string;
  row: ProviderProfileView<TAttempt>;
  busy: boolean;
  onStartLogin: () => void;
  renderPending: (attempt: TAttempt) => ReactNode;
  footer?: ReactNode;
}) {
  const attempt = row.attempt;
  const pending = attempt?.status === "starting" || attempt?.status === "pending";
  const saving = attempt?.status === "saving";
  const inProgress = pending || saving;

  return (
    <section className="rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4 min-w-0">
      <div className="flex justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold">
            {providerLabel} {row.profile}
          </h2>
          <p className="text-sm text-muted capitalize">{row.role}</p>
        </div>
        <span className="text-xs self-start rounded-full bg-canvas border border-hairline px-2.5 py-1 flex-shrink-0">
          {row.state}
        </span>
      </div>
      <dl className="text-sm space-y-2">
        <div>
          <dt className="text-muted">Saved account</dt>
          <dd className="break-all">{row.account ?? "Unknown"}</dd>
        </div>
        <div>
          <dt className="text-muted">Credentials</dt>
          <dd>{row.saved_login ? "Saved sign-in · validity not checked" : "No saved sign-in"}</dd>
        </div>
        <div>
          <dt className="text-muted">Last successful login</dt>
          <dd>{row.last_login_at ? formatDate(row.last_login_at) : "Unknown"}</dd>
        </div>
        {row.owner && (
          <div>
            <dt className="text-muted">{OWNER_LABELS[row.state] ?? "In use by"}</dt>
            <dd className="break-words">{row.owner}</dd>
          </div>
        )}
        {row.state === "reserving" && row.clearable_at && (
          <div>
            <dt className="text-muted">Clearable after</dt>
            <dd>{formatDate(row.clearable_at)}</dd>
          </div>
        )}
      </dl>
      {attempt && (
        <div className="border-t border-hairline pt-4 space-y-3" aria-live="polite">
          <p className="text-sm font-medium">
            Latest login: {attempt.status === "succeeded" ? "Sign-in saved" : attempt.status}
          </p>
          {attempt.error && (
            <p role="alert" className="text-sm text-error break-words">
              {attempt.error}
            </p>
          )}
          {saving && <p className="text-sm text-muted">{savingLabel}</p>}
          {pending && renderPending(attempt)}
        </div>
      )}
      {!inProgress && (
        <button
          type="button"
          disabled={busy || row.state !== "available"}
          onClick={onStartLogin}
          className="w-full sm:w-auto rounded-lg bg-primary hover:bg-primary-active text-on-primary px-4 py-2.5 sm:py-2 text-sm font-medium transition-colors disabled:opacity-50"
        >
          {row.saved_login ? "Re-login" : "Login"} to {row.profile}
        </button>
      )}
      {row.state !== "available" && !inProgress && (
        <p className="text-xs text-muted">{claimNote(row.state)} Login is unavailable until this profile is free.</p>
      )}
      {footer}
    </section>
  );
}
