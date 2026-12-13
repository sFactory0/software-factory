"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { ExternalLink, Loader2, RefreshCw } from "lucide-react";
import { useOpenIssues } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const button = "rounded-lg border border-hairline px-3 py-2 text-sm font-medium disabled:opacity-40 hover:bg-surface-soft";

/**
 * A repository's open GitHub issues, five at a time, for choosing which ones to work on. Open in
 * Builder fills the Builder from the Work on Issues Template; launching happens there (ADR 0123).
 */
export function OpenIssuesPanel({ repo }: { repo: string }) {
  const router = useRouter();
  const open = useOpenIssues();
  const { show } = open;
  useEffect(() => {
    void show(repo);
  }, [repo, show]);

  if (!repo) {
    return (
      <div className="rounded-xl border border-dashed border-hairline p-10 text-center text-sm text-muted">
        Choose a repository above to list its open issues.
      </div>
    );
  }

  const picked = new Set(open.selected.map((issue) => issue.number));
  const count = open.selected.length;

  async function openInBuilder() {
    if (await open.openInBuilder()) router.push("/");
  }

  return (
    <section id="open-issues-panel" className="rounded-xl border border-hairline bg-surface-card p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-semibold text-ink break-all">Open issues in {repo}</h3>
          <p className="text-xs text-muted">
            {open.refreshedAt ? `Last refreshed ${formatDate(open.refreshedAt)}` : "Never refreshed — click Refresh to fetch from GitHub."}
          </p>
        </div>
        <button type="button" className={`${button} inline-flex items-center gap-1.5`} disabled={open.loading} onClick={() => void open.refresh()}>
          <RefreshCw className={`w-3.5 h-3.5 ${open.loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {open.error && (
        <div role="alert" className="rounded-lg border border-error/30 bg-error/10 p-3 text-sm text-error break-words">
          {open.error}
        </div>
      )}

      {!open.loaded && open.loading ? (
        <p className="text-sm text-muted">Loading saved open issues…</p>
      ) : open.loaded && open.available === false ? (
        <p className="text-sm text-muted">No saved open issues for this page. Click Refresh to fetch them from GitHub.</p>
      ) : open.loaded && open.issues.length === 0 ? (
        <p className="text-sm text-muted">No open issues in this repository.</p>
      ) : (
        <ul className="divide-y divide-hairline border border-hairline rounded-lg" aria-label="Open issues">
          {open.issues.map((issue) => (
            <li key={issue.number} className="flex items-start gap-3 p-3">
              <input
                id={`open-issue-${issue.number}`}
                type="checkbox"
                checked={picked.has(issue.number)}
                onChange={() => open.toggle(issue)}
                className="mt-1 rounded border-hairline text-primary focus:ring-0"
              />
              <label htmlFor={`open-issue-${issue.number}`} className="min-w-0 flex-1 cursor-pointer space-y-1">
                <span className="block text-sm text-ink break-words">
                  <span className="font-mono text-muted mr-1.5">#{issue.number}</span>
                  {issue.title}
                </span>
                <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  {issue.labels.map((label) => (
                    <span key={label} className="px-2 py-0.5 rounded-full border border-hairline bg-canvas text-[11px] text-body">
                      {label}
                    </span>
                  ))}
                  <span>Updated {formatDate(issue.updated_at)}</span>
                </span>
              </label>
              <a
                href={issue.url}
                target="_blank"
                rel="noreferrer"
                aria-label={`Open issue #${issue.number} on GitHub`}
                className="p-1 text-muted hover:text-ink flex-shrink-0"
              >
                <ExternalLink className="w-4 h-4" />
              </a>
            </li>
          ))}
        </ul>
      )}

      {open.nextCursor && (
        <button type="button" className={`${button} w-full inline-flex items-center justify-center gap-2`} disabled={open.loading} onClick={() => void open.loadMore()}>
          {open.loading && <Loader2 className="w-4 h-4 animate-spin" />}
          Load more
        </button>
      )}

      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pt-1 border-t border-hairline">
        <p className="text-sm text-muted pt-2 sm:pt-0">
          <span id="open-issues-selected-count" className="text-ink font-medium">{count} selected</span>
          {count > 0 && (
            <>
              {" · "}
              <button type="button" className="text-primary-active underline" onClick={() => open.clearSelection()}>
                Clear
              </button>
            </>
          )}
        </p>
        <button
          id="open-issues-open-in-builder"
          type="button"
          disabled={count === 0}
          onClick={() => void openInBuilder()}
          className="w-full sm:w-auto rounded-lg px-4 py-2.5 sm:py-2 text-sm font-semibold bg-primary hover:bg-primary-active text-on-primary disabled:opacity-50"
        >
          Open in Builder
        </button>
      </div>
      <p className="text-xs text-muted">
        Fills the Builder with the Work on Issues Template from Factory Settings. Review the prompt and
        sandbox there, then launch one workspace for all selected issues.
      </p>
    </section>
  );
}
