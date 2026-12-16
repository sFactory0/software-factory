"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Inbox, RefreshCw } from "lucide-react";
import { AgentFeedbackReportCard } from "@/components/agent-feedback/report-card";
import { TriageDialog } from "@/components/agent-feedback/triage-dialog";
import { quietControl } from "@/components/agent-feedback/classes";
import { useFeedback, useNotify } from "@/hooks/use-dashboard";
import {
  AGENT_FEEDBACK_PAGE_SIZE,
  deleteAgentFeedbackReport,
  fetchAgentFeedbackPage,
  pageCount,
  pageRange,
  reloadPageAfterDelete,
  triageAgentFeedbackReport,
  type AgentFeedbackFetch,
  type AgentFeedbackReport,
  type AgentFeedbackReportsPage,
  type AgentFeedbackTriageStatus,
} from "@/lib/dashboard/agent-feedback";

const browserFetch: AgentFeedbackFetch = (input, init) => fetch(input, init);

function messageOf(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

interface TriageRequest {
  report: AgentFeedbackReport;
  status: AgentFeedbackTriageStatus;
}

/** The Agent Feedback Inbox: loads the reports three at a time and wires triage and delete to the control plane. */
export function AgentFeedbackPage() {
  const notify = useNotify();
  const { confirm } = useFeedback();
  const [data, setData] = useState<AgentFeedbackReportsPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [triageRequest, setTriageRequest] = useState<TriageRequest | null>(null);
  // The page on screen. Reloads read it, so an action never throws the operator back to page 1.
  const shownPage = useRef(1);
  // Each load takes a ticket. Only the newest one may update the screen.
  const latestLoad = useRef(0);

  const showPage = useCallback(async (request: () => Promise<AgentFeedbackReportsPage>) => {
    const ticket = ++latestLoad.current;
    setLoading(true);
    setError(null);
    try {
      const next = await request();
      if (ticket !== latestLoad.current) return;
      shownPage.current = next.page;
      setData(next);
    } catch (err) {
      if (ticket === latestLoad.current) setError(messageOf(err));
    } finally {
      if (ticket === latestLoad.current) setLoading(false);
    }
  }, []);

  const reloadShownPage = useCallback(
    () => showPage(() => fetchAgentFeedbackPage(browserFetch, shownPage.current)),
    [showPage],
  );

  useEffect(() => {
    void reloadShownPage();
  }, [reloadShownPage]);

  async function removeReport(report: AgentFeedbackReport) {
    const accepted = await confirm({
      title: "Delete report",
      message: `Delete "${report.title}" from the inbox? Agents that retry its submission will not recreate it.`,
      confirmLabel: "Delete",
      destructive: true,
    });
    if (!accepted) return;
    setDeletingId(report.id);
    try {
      await deleteAgentFeedbackReport(browserFetch, report.id);
    } catch (err) {
      setDeletingId(null);
      notify(`Delete failed: ${messageOf(err)}`, "error");
      return;
    }
    setDeletingId(null);
    notify(`Deleted "${report.title}".`, "success");
    await showPage(() => reloadPageAfterDelete(browserFetch, shownPage.current));
  }

  async function submitTriage(
    report: AgentFeedbackReport,
    status: AgentFeedbackTriageStatus,
    note: string,
  ): Promise<string | null> {
    try {
      await triageAgentFeedbackReport(browserFetch, report.id, status, note);
    } catch (err) {
      return messageOf(err);
    }
    setTriageRequest(null);
    notify(
      status === "resolved" ? `Resolved "${report.title}".` : `Dismissed "${report.title}".`,
      "success",
    );
    await reloadShownPage();
    return null;
  }

  return (
    <>
      <AgentFeedbackView
        data={data}
        loading={loading}
        error={error}
        deletingId={deletingId}
        onPage={(page) => void showPage(() => fetchAgentFeedbackPage(browserFetch, page))}
        onRefresh={() => void reloadShownPage()}
        onResolve={(report) => setTriageRequest({ report, status: "resolved" })}
        onDismiss={(report) => setTriageRequest({ report, status: "dismissed" })}
        onDelete={(report) => void removeReport(report)}
      />
      {triageRequest && (
        <TriageDialog
          report={triageRequest.report}
          status={triageRequest.status}
          onSubmit={(note) => submitTriage(triageRequest.report, triageRequest.status, note)}
          onCancel={() => setTriageRequest(null)}
        />
      )}
    </>
  );
}

export function AgentFeedbackView({
  data,
  loading,
  error,
  deletingId = null,
  onPage,
  onRefresh,
  onResolve,
  onDismiss,
  onDelete,
}: {
  data: AgentFeedbackReportsPage | null;
  loading: boolean;
  error: string | null;
  deletingId?: string | null;
  onPage: (page: number) => void;
  onRefresh: () => void;
  onResolve: (report: AgentFeedbackReport) => void;
  onDismiss: (report: AgentFeedbackReport) => void;
  onDelete: (report: AgentFeedbackReport) => void;
}) {
  const size = data?.page_size || AGENT_FEEDBACK_PAGE_SIZE;
  const pages = data ? Math.max(1, pageCount(data.total, size)) : 1;
  const range = data ? pageRange(data.page, size, data.total) : { first: 0, last: 0 };
  const reports = data?.reports ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
        <div>
          <h2 className="text-base sm:text-lg font-semibold text-ink flex items-center gap-2">
            <Inbox className="w-4 h-4 text-primary" />
            <span>Agent Feedback Inbox</span>
          </h2>
          <p className="mt-1 text-xs text-muted">
            Problem reports and improvement proposals that agents in Development Sandboxes submitted. Resolve or
            dismiss an open report with a note, or delete it.
          </p>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={onRefresh}
          className={`${quietControl} self-start sm:self-auto`}
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-error/40 bg-error/10 px-4 py-3 text-xs text-error break-words"
        >
          {`Agent feedback could not be loaded: ${error}`}
        </div>
      )}

      {!data && loading && (
        <div
          aria-live="polite"
          className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted"
        >
          Loading agent feedback...
        </div>
      )}

      {data && data.total === 0 && (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted">
          No agent feedback yet.
        </div>
      )}

      {data && data.total > 0 && reports.length === 0 && (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted">
          No reports on this page.
        </div>
      )}

      {reports.length > 0 && (
        <div className="space-y-3" aria-busy={loading}>
          {reports.map((report) => (
            <AgentFeedbackReportCard
              key={report.id}
              report={report}
              busy={loading || deletingId !== null}
              deleting={deletingId === report.id}
              onResolve={() => onResolve(report)}
              onDismiss={() => onDismiss(report)}
              onDelete={() => onDelete(report)}
            />
          ))}
        </div>
      )}

      {data && data.total > 0 && (
        <nav
          aria-label="Agent feedback pagination"
          className="flex flex-wrap items-center justify-between gap-3 text-sm"
        >
          <p className="text-muted" aria-live="polite">
            {`Showing ${range.first}–${range.last} of ${data.total} · Page ${data.page} of ${pages}`}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={loading || data.page <= 1}
              onClick={() => onPage(data.page - 1)}
              className="rounded-lg border border-hairline px-3 py-2 disabled:opacity-50"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={loading || data.page >= pages}
              onClick={() => onPage(data.page + 1)}
              className="rounded-lg border border-hairline px-3 py-2 disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
