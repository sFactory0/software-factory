"use client";

import { Activity, RefreshCw } from "lucide-react";
import type { ProjectStatus, ProjectStatusSection } from "@dashboard/types";

const STATE_STYLE: Record<string, string> = {
  known: "border-success/30 bg-success/10 text-success",
  unknown: "border-warning/30 bg-warning/10 text-warning",
  absent: "border-warning/30 bg-warning/10 text-warning",
  pending: "border-primary/30 bg-primary/10 text-primary",
  blocked: "border-danger/40 bg-danger/10 text-danger",
  degraded: "border-warning/30 bg-warning/10 text-warning",
};

function Section({ section }: { section: ProjectStatusSection }) {
  return (
    <div className="rounded-xl border border-hairline bg-canvas p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-xs font-semibold text-ink">{section.title}</h4>
          <p className="mt-0.5 font-mono text-[10px] text-muted">source: {section.source}</p>
        </div>
        <span
          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
            STATE_STYLE[section.state] ?? STATE_STYLE.unknown
          }`}
        >
          {section.state}
        </span>
      </div>
      {section.lines.length > 0 && (
        <ul className="mt-2 space-y-1 text-[11px] text-body">
          {section.lines.map((line) => (
            <li key={line} className="font-mono break-words">
              {line}
            </li>
          ))}
        </ul>
      )}
      {section.error && (
        <p role="alert" className="mt-2 text-[11px] text-warning">
          {section.error}
        </p>
      )}
    </div>
  );
}

/**
 * Host-visible half of `projects status`: instructions, Project Store records, the GitHub head and
 * deployment health. The local checkout, installed packages and payload check exist only in the CLI
 * report, so this panel never claims they are clean.
 */
export function ProjectStatusPanel({
  repo,
  status,
  loading,
  error,
  onCheck,
}: {
  repo: string;
  status: ProjectStatus | null;
  loading: boolean;
  error: string | null;
  onCheck: () => void;
}) {
  return (
    <section
      aria-labelledby="project-status"
      className="space-y-3 rounded-2xl border border-hairline bg-surface-soft p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 id="project-status" className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Activity className="h-4 w-4 text-primary" />
            Project status · {repo}
          </h3>
          <p className="mt-1 text-xs text-muted">
            Read-only and source-labelled. Facts the Factory Host cannot see, such as the local
            checkout and payload check, are reported as unknown here; run
            <code className="mx-1 font-mono">modal-sandbox projects status {repo} --dir .</code>
            in the workspace for those.
          </p>
        </div>
        <button
          type="button"
          onClick={onCheck}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-card disabled:opacity-45"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          {loading ? "Checking…" : "Check status"}
        </button>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-xs text-ink">
          Status could not be read: {error}
        </div>
      )}

      {status ? (
        <>
          <div className="grid gap-3 lg:grid-cols-2">
            {status.sections.map((section) => (
              <Section key={section.key} section={section} />
            ))}
          </div>
          <p className="rounded-xl border border-primary/30 bg-primary/5 px-3 py-2 text-xs text-ink">
            <span className="font-semibold">Next action:</span> {status.next_action}
          </p>
        </>
      ) : (
        !loading &&
        !error && (
          <p className="rounded-xl border border-hairline bg-canvas px-3 py-2 text-xs text-muted">
            Check status to read the recorded features, default branch, deployment health, and
            instruction contract.
          </p>
        )
      )}
    </section>
  );
}
