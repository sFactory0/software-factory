import type { ReactNode } from "react";
import {
  formatFactoryTime,
  pullRequestHref,
  reportCategoryLabel,
  reportStatusLabel,
  reportTypeLabel,
  textOrDash,
  uncommittedChangesLabel,
  valueOrUnknown,
  type AgentFeedbackProvenance,
  type AgentFeedbackReport,
} from "@/lib/dashboard/agent-feedback";
import { dangerControl, primaryControl, quietControl } from "./classes";

const STATUS_BADGES: Record<string, string> = {
  open: "border-warning/40 bg-warning/15 text-warning",
  resolved: "border-success/40 bg-success/15 text-success",
  dismissed: "border-hairline bg-canvas text-muted",
};

const CHIP = "px-2 py-0.5 rounded-full text-[11px] font-medium border border-hairline bg-canvas text-body";

function Field({
  label,
  wide = false,
  mono = false,
  children,
}: {
  label: string;
  wide?: boolean;
  mono?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={`min-w-0 space-y-1 ${wide ? "sm:col-span-2" : ""}`}>
      <dt className="text-[11px] font-semibold uppercase tracking-wider text-muted">{label}</dt>
      <dd className={`text-ink whitespace-pre-wrap break-words ${mono ? "font-mono break-all" : ""}`}>{children}</dd>
    </div>
  );
}

/** One Agent Feedback Report: its status, every field it carries, its provenance, and the triage actions. */
export function AgentFeedbackReportCard({
  report,
  busy,
  deleting,
  onResolve,
  onDismiss,
  onDelete,
}: {
  report: AgentFeedbackReport;
  busy: boolean;
  deleting: boolean;
  onResolve: () => void;
  onDismiss: () => void;
  onDelete: () => void;
}) {
  const provenance: Partial<AgentFeedbackProvenance> = report.provenance ?? {};
  const pullRequestUrl = provenance.pull_request_url ?? null;
  const pullRequest = pullRequestHref(pullRequestUrl);
  const triaged = Boolean(report.triaged_at || report.resolution_note);
  const headingId = `agent-feedback-${report.id}`;

  return (
    <article
      data-agent-feedback-id={report.id}
      aria-labelledby={`${headingId}-title`}
      className="rounded-2xl border border-hairline bg-surface-soft p-4 sm:p-5 space-y-4 shadow-xs min-w-0"
    >
      <header className="space-y-2 min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <span
            className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold border ${
              STATUS_BADGES[report.status] ?? STATUS_BADGES.dismissed
            }`}
          >
            {reportStatusLabel(report.status)}
          </span>
          <span className={CHIP}>{reportTypeLabel(report.type)}</span>
          <span className={CHIP}>{reportCategoryLabel(report.category)}</span>
        </div>
        <h3 id={`${headingId}-title`} className="text-sm sm:text-base font-semibold text-ink break-words">
          {report.title}
        </h3>
        <p className="text-[11px] text-muted font-mono break-all">
          {`${report.id} · created ${formatFactoryTime(report.created_at)}`}
        </p>
      </header>

      <dl className="grid gap-3 sm:grid-cols-2 text-sm">
        <Field label="Observation" wide>{valueOrUnknown(report.observation)}</Field>
        <Field label="Expected behaviour">{textOrDash(report.expected_behavior)}</Field>
        <Field label="Impact">{valueOrUnknown(report.impact)}</Field>
        <Field label="Suspected cause">{textOrDash(report.suspected_cause)}</Field>
        <Field label="Evidence" wide>
          {report.evidence && report.evidence.trim() ? (
            <pre className="rounded-xl border border-hairline bg-canvas p-3 text-xs font-mono text-ink whitespace-pre-wrap break-words overflow-x-auto">
              {report.evidence}
            </pre>
          ) : (
            textOrDash(report.evidence)
          )}
        </Field>
        <Field label="Recommendation" wide>{textOrDash(report.recommendation)}</Field>
        <Field label="Observed">{formatFactoryTime(report.observed_at, "Unknown")}</Field>
      </dl>

      <section aria-labelledby={`${headingId}-provenance`} className="space-y-2 border-t border-hairline pt-3">
        <h4 id={`${headingId}-provenance`} className="text-[11px] font-semibold uppercase tracking-wider text-muted">
          Provenance
        </h4>
        <dl className="grid gap-3 sm:grid-cols-2 text-xs">
          <Field label="Implementation" wide>{valueOrUnknown(provenance.implementation_summary)}</Field>
          <Field label="Target repository" mono>{valueOrUnknown(provenance.target_repository)}</Field>
          <Field label="Branch" mono>{valueOrUnknown(provenance.branch)}</Field>
          <Field label="Source revision" mono>{valueOrUnknown(provenance.source_revision)}</Field>
          <Field label="Uncommitted changes">{uncommittedChangesLabel(provenance.uncommitted_changes)}</Field>
          <Field label="Pull request" mono>
            {pullRequest ? (
              <a
                href={pullRequest}
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary-active hover:underline"
              >
                {pullRequest}
              </a>
            ) : (
              valueOrUnknown(pullRequestUrl)
            )}
          </Field>
          <Field label="Merge commit" mono>{valueOrUnknown(provenance.merge_commit)}</Field>
          <Field label="Sandbox" mono>{valueOrUnknown(provenance.sandbox_id)}</Field>
          <Field label="Submitted with credential" mono>{valueOrUnknown(report.credential_id)}</Field>
        </dl>
      </section>

      {triaged && (
        <section aria-label="Triage" className="space-y-2 border-t border-hairline pt-3">
          <dl className="grid gap-3 sm:grid-cols-2 text-sm">
            <Field label="Triaged">{formatFactoryTime(report.triaged_at)}</Field>
            <Field label="Resolution note" wide>{textOrDash(report.resolution_note)}</Field>
          </dl>
        </section>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-hairline pt-3">
        <button type="button" disabled={busy} onClick={onDelete} className={`${dangerControl} mr-auto`}>
          {deleting ? "Deleting..." : "Delete"}
        </button>
        {report.status === "open" && (
          <>
            <button type="button" disabled={busy} onClick={onDismiss} className={quietControl}>
              Dismiss
            </button>
            <button type="button" disabled={busy} onClick={onResolve} className={primaryControl}>
              Resolve
            </button>
          </>
        )}
      </div>
    </article>
  );
}
