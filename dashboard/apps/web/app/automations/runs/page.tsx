"use client";

import Link from "next/link";
import { useAutomations } from "@/hooks/use-dashboard";
import { issueWorkspaceHref } from "@/lib/dashboard/issue-links";

const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const button =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft";

function label(status: string) {
  return status.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function AutomationRunsPage() {
  const automations = useAutomations();
  const runs = [...automations.runs].sort((a, b) =>
    (b.started_at ?? b.scheduled_at ?? "").localeCompare(
      a.started_at ?? a.scheduled_at ?? "",
    ),
  );

  return (
    <div className="space-y-5">
      <header>
        <div className="mb-2 flex flex-wrap gap-2">
          <Link className={button} href="/automations">Issues</Link>
          <Link className={button} href="/automations/tasks">Saved tasks</Link>
          <span className={`${button} border-primary/30 bg-primary/10 text-primary-active`}>Runs</span>
        </div>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary-active">Factory Automations</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight sm:text-3xl">Runs</h1>
        <p className="mt-2 max-w-3xl text-sm text-muted">
          Saved execution history for Issue work and Saved tasks. The run canvas is optional detailed
          inspection; it is not a second place to start or control work.
        </p>
      </header>

      {automations.error && (
        <p role="alert" className="rounded-xl border border-error/40 bg-error/5 p-3 text-sm text-error">
          {automations.error}
        </p>
      )}

      <section className={card}>
        {automations.loading && !runs.length && <p className="text-sm text-muted">Loading runs…</p>}
        {!automations.loading && !runs.length && <p className="text-sm text-muted">No runs recorded yet.</p>}
        <ul className="space-y-2">
          {runs.map((run) => {
            const issue = run.issue;
            return (
              <li key={run.id} className="rounded-xl border border-hairline bg-canvas p-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                      <span>{issue ? `#${issue.number} ${issue.title ?? ""}` : `Run ${run.id.slice(0, 8)}`}</span>
                      <span className="rounded-full bg-surface-soft px-2 py-0.5 text-[11px] font-normal">
                        {label(run.status)}
                      </span>
                    </p>
                    <p className="mt-1 text-xs text-muted">
                      {run.source} · revision {run.task_revision} · {run.started_at ?? run.scheduled_at ?? "Not started"}
                      {run.finished_at ? ` · finished ${run.finished_at}` : ""}
                    </p>
                    {run.error && <p className="mt-1 text-sm text-error">{run.error}</p>}
                    {(run.checkout_survived != null || run.conversation_survived != null) && (
                      <p className="mt-1 text-xs text-muted">
                        Checkout: {run.checkout_survived === true ? "survived" : run.checkout_survived === false ? "lost" : "not checked"}
                        {" · "}T3 conversation: {run.conversation_survived === true ? "survived" : run.conversation_survived === false ? "lost" : "not checked"}
                      </p>
                    )}
                    {run.artifact_path && <p className="mt-1 break-all text-xs text-muted">Preserved host bundle: <code className="font-mono">{run.artifact_path}</code></p>}
                    {run.summary && <p className="mt-1 text-sm">{run.summary}</p>}
                  </div>
                  <div className="flex flex-wrap gap-3 text-sm">
                    {issue && (
                      <Link className="text-primary-active underline" href={issueWorkspaceHref(issue.repo, issue.number)}>
                        Open Issue
                      </Link>
                    )}
                    <Link className="text-primary-active underline" href={`/automations/runs/${encodeURIComponent(run.id)}`}>
                      Run canvas
                    </Link>
                    {run.pr_url && (
                      <a className="text-primary-active underline" href={run.pr_url} target="_blank" rel="noreferrer">
                        Pull request
                      </a>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
