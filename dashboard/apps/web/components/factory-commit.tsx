import type { FactoryCommitStatusView, FactoryRevisionComparison } from "@dashboard/types";
import { RefreshCw } from "lucide-react";
import { formatDate } from "@/lib/format";
import { normalizeFactoryCommit } from "@/lib/factory-commit";

function statusLabel(comparison: FactoryRevisionComparison | undefined): string {
  if (!comparison) return "Not checked";
  switch (comparison.state) {
    case "up_to_date":
      return "Up to date";
    case "behind":
      return `${comparison.behind_main} ${comparison.behind_main === 1 ? "commit" : "commits"} behind main`;
    case "ahead":
      return `Ahead of main by ${comparison.ahead_of_main} ${comparison.ahead_of_main === 1 ? "commit" : "commits"}`;
    case "diverged":
      return `Diverged: ${comparison.behind_main} behind, ${comparison.ahead_of_main} ahead`;
    case "unavailable":
      return comparison.error && /not found/i.test(comparison.error) ? "Not found on GitHub" : "Unavailable";
  }
}

function statusTone(comparison: FactoryRevisionComparison | undefined): string {
  if (!comparison) return "text-muted";
  if (comparison.state === "up_to_date") return "text-success";
  if (comparison.state === "unavailable") return "text-warning";
  return "text-ink";
}

export function FactoryCommitStatus({
  revision,
  view,
}: {
  revision: string | null | undefined;
  view: FactoryCommitStatusView;
}) {
  const key = normalizeFactoryCommit(revision);
  if (!key) {
    return (
      <span
        className="font-sans text-xs text-muted"
        title="No Factory creation revision was recorded for this entry"
        data-testid="factory-commit-status"
      >
        Unknown revision
      </span>
    );
  }
  const comparison = view.revisions?.[key];
  const short = comparison?.commit?.short?.slice(0, 7) || key.slice(0, 7);
  const href = comparison?.commit?.url || (
    view.repository ? `https://github.com/${view.repository}/commit/${key}` : null
  );
  const lastChecked = view.checked_at ? formatDate(view.checked_at) : "never";
  return (
    <span
      className="inline-flex flex-wrap items-center gap-x-1 font-sans text-xs"
      title={`Commit status last checked ${lastChecked}`}
      data-testid="factory-commit-status"
    >
      <span className="text-muted">Factory</span>
      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          className="font-mono font-semibold text-primary-active underline decoration-primary/40 underline-offset-2"
          title="Open this Factory commit on GitHub"
        >
          {short}
        </a>
      ) : (
        <span className="font-mono font-semibold text-body">{short}</span>
      )}
      <span className="text-muted">·</span>
      <span className={statusTone(comparison)}>{statusLabel(comparison)}</span>
    </span>
  );
}

export function FactoryCommitLastChecked({ view }: { view: FactoryCommitStatusView }) {
  return (
    <span className="text-[11px] text-muted" data-testid="factory-commit-checked-at">
      {view.checked_at ? `Last checked ${formatDate(view.checked_at)}` : "Never checked"}
    </span>
  );
}

export function FactoryCommitButton({
  refreshing,
  onClick,
}: {
  refreshing: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={refreshing}
      onClick={onClick}
      title="Compare all Factory creation commits in this section with the latest main commit"
      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 sm:py-1 rounded-lg bg-canvas hover:bg-surface-card border border-hairline text-xs font-medium text-ink transition-colors disabled:opacity-50"
    >
      <RefreshCw className={`w-3 h-3 ${refreshing ? "animate-spin text-primary" : ""}`} />
      <span>{refreshing ? "Refreshing commit status..." : "Refresh commit status"}</span>
    </button>
  );
}

export function FactoryCommitStatusError({ view }: { view: FactoryCommitStatusView }) {
  if (!view.error) return null;
  return (
    <div
      role="alert"
      data-testid="factory-commit-error"
      className="rounded-xl border border-error/40 bg-error/10 px-4 py-3 text-xs text-error"
    >
      {view.error}
      {view.checked_at ? ` Showing saved commit status from ${formatDate(view.checked_at)}.` : ""}
    </div>
  );
}
