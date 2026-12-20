"use client";

import { useState } from "react";
import type { ComparisonProposalPreview, ProjectComparison } from "@dashboard/types";
import { Loader2, ShieldAlert } from "lucide-react";
import {
  declineProjectComparisonProposal,
  fileProjectComparisonProposal,
  previewAbsorptionProposalFile,
} from "@/lib/projects";

export function ProjectComparisonPanel({
  repo,
  comparison,
  onReload,
  onNotify,
}: {
  repo: string;
  comparison: ProjectComparison;
  onReload: () => Promise<void>;
  onNotify?: (message: string, type?: "success" | "error" | "info") => void;
}) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [filePreview, setFilePreview] = useState<ComparisonProposalPreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function decline(proposalId: string) {
    setBusyId(proposalId);
    setError(null);
    try {
      await declineProjectComparisonProposal(repo, proposalId);
      await onReload();
      onNotify?.(`Declined proposal ${proposalId}`, "success");
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      onNotify?.(`Decline failed: ${message}`, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function prepareFile(proposalId: string) {
    setBusyId(proposalId);
    setError(null);
    try {
      const preview = await previewAbsorptionProposalFile(repo, proposalId);
      if (!preview.leak_check.passed) {
        setError("The proposal did not pass the leak check. Edit it in the private report first.");
        return;
      }
      setFilePreview(preview);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      onNotify?.(`File preparation failed: ${message}`, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function confirmFile() {
    if (!filePreview) return;
    setBusyId(filePreview.proposal_id);
    setError(null);
    try {
      const result = await fileProjectComparisonProposal(repo, filePreview.proposal_id, filePreview.sha256);
      setFilePreview(null);
      await onReload();
      onNotify?.(`Filed ${result.issue_url}`, "success");
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      onNotify?.(`File failed: ${message}`, "error");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="rounded-xl border border-hairline bg-surface-soft p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted">Implementation Comparison · {repo}</h4>
        <span className="font-mono text-[11px] text-muted">{comparison.compared_commit.slice(0, 12)}</span>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-error/40 bg-error/10 px-3 py-2 text-xs text-error">
          {error}
        </div>
      )}

      <div className="grid gap-2 sm:grid-cols-2">
        {comparison.areas.map((area) => (
          <div key={area.area} className="rounded-lg border border-hairline bg-canvas px-3 py-2 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono font-semibold text-ink">{area.area}</span>
              <span className="text-muted">{area.verdict}</span>
            </div>
            <p className="mt-1 text-[11px] text-muted">{area.reason}</p>
          </div>
        ))}
      </div>

      {comparison.proposals.length > 0 ? (
        <ul className="space-y-1.5 text-xs">
          {comparison.proposals.map((proposal) => {
            const decided = ["filed", "declined"].includes(proposal.status);
            return (
              <li
                key={proposal.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2"
              >
                <span className="min-w-0">
                  <span className="font-mono text-ink">{proposal.id}</span>
                  <span className="ml-2 text-muted">{proposal.title}</span>
                </span>
                <span className="flex items-center gap-2 text-[11px] text-muted">
                  {proposal.status}
                  {proposal.issue_url && (
                    <a href={proposal.issue_url} target="_blank" rel="noreferrer" className="underline text-primary-active">
                      issue
                    </a>
                  )}
                  {!decided && (
                    <>
                      <button
                        type="button"
                        disabled={busyId === proposal.id}
                        onClick={() => void prepareFile(proposal.id)}
                        className="rounded border border-hairline bg-surface-soft px-2 py-1 font-semibold text-ink hover:bg-surface-card disabled:opacity-45"
                      >
                        File
                      </button>
                      <button
                        type="button"
                        disabled={busyId === proposal.id}
                        onClick={() => void decline(proposal.id)}
                        className="rounded border border-hairline bg-surface-soft px-2 py-1 font-semibold text-ink hover:bg-surface-card disabled:opacity-45"
                      >
                        Decline
                      </button>
                    </>
                  )}
                  {busyId === proposal.id && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                </span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-xs text-muted">No Project Absorption Proposals in the latest Implementation Comparison.</p>
      )}

      {filePreview && (
        <div className="rounded-xl border border-primary/40 bg-canvas p-3 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-primary-active">
            <ShieldAlert className="h-4 w-4" />
            Review the exact public text before filing
          </div>
          <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-hairline bg-surface-soft p-3 text-[11px] font-mono text-ink">
            {filePreview.exact_text}
          </pre>
          <div className="flex items-center justify-between gap-2 text-[11px] text-muted">
            <span className="font-mono">sha256 {filePreview.sha256.slice(0, 12)}…</span>
            <span className="flex gap-2">
              <button
                type="button"
                onClick={() => setFilePreview(null)}
                className="rounded border border-hairline bg-surface-soft px-2.5 py-1 font-semibold text-ink"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busyId === filePreview.proposal_id}
                onClick={() => void confirmFile()}
                className="rounded bg-primary px-2.5 py-1 font-semibold text-on-primary disabled:opacity-45"
              >
                {busyId === filePreview.proposal_id ? "Filing…" : "Confirm & file"}
              </button>
            </span>
          </div>
        </div>
      )}
    </section>
  );
}
