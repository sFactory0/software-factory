"use client";

import { useCallback, useEffect, useReducer, useRef } from "react";
import type { SandboxSummary } from "@dashboard/types";
import { AlertCircle, FileText, Loader2, RefreshCw, X } from "lucide-react";
import { SandboxContextView } from "@/components/sandbox-context-view";
import { copyToClipboard, formatDate } from "@/lib/format";
import { INITIAL_CONTEXT_LOAD, readSandboxContext, reduceContextLoad } from "@/lib/sandbox-context";

export interface SandboxContextModalProps {
  target: SandboxSummary | null;
  onClose: () => void;
  onToast: (message: string, type?: "info" | "error" | "success") => void;
}

/** Shows what a running Modal sandbox holds now. It reads on open and on Refresh; nothing is polled (ADR 0199). */
export function SandboxContextModal({ target, onClose, onToast }: SandboxContextModalProps) {
  if (!target) return null;
  return (
    <SandboxContextModalContent key={`${target.id}:${target.profile ?? ""}`} target={target} onClose={onClose} onToast={onToast} />
  );
}

function SandboxContextModalContent({ target, onClose, onToast }: SandboxContextModalProps & { target: SandboxSummary }) {
  const { id, profile } = target;
  const [state, dispatch] = useReducer(reduceContextLoad, INITIAL_CONTEXT_LOAD);
  const { response, loading, error } = state;
  const requestRef = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    readSandboxContext({ id, profile }, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) dispatch({ type: "loaded", response: next });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        dispatch({ type: "failed", message: err instanceof Error ? err.message : String(err) });
      });
  }, [id, profile]);

  useEffect(() => {
    load();
    return () => requestRef.current?.abort();
  }, [load]);

  function refresh() {
    dispatch({ type: "started" });
    load();
  }

  const copy = useCallback(
    async (text: string, label: string) => {
      const copied = await copyToClipboard(text);
      onToast(copied ? `${label} copied` : `Could not copy ${label.toLowerCase()}`, copied ? "success" : "error");
    },
    [onToast],
  );

  const observed = response?.observed_at ? `Observed ${formatDate(response.observed_at)}` : null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Workstation Context"
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={onClose}
    >
      <div
        className="bg-canvas border border-hairline rounded-2xl max-w-3xl w-full p-4 sm:p-6 shadow-2xl flex flex-col max-h-[90dvh] overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-hairline pb-3 sm:pb-4 flex-shrink-0">
          <div className="min-w-0">
            <h3 className="text-base font-semibold text-ink flex items-center gap-2">
              <FileText className="w-4 h-4 text-primary flex-shrink-0" />
              <span>Workstation Context</span>
            </h3>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted font-mono">
              <span className="truncate max-w-xs">{target.name || target.id}</span>
              {target.profile && (
                <span className="px-1.5 py-0.5 rounded bg-primary/10 text-primary-active border border-primary/25 text-[11px]">
                  {target.profile}
                </span>
              )}
              {loading ? (
                <span className="inline-flex items-center gap-1 font-sans text-[11px]">
                  <Loader2 className="w-3 h-3 animate-spin" />
                  {response ? "Refreshing" : "Reading the sandbox"}
                </span>
              ) : (
                observed && <span className="font-sans text-[11px]">{observed}</span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="p-1.5 -mr-1 text-muted hover:text-ink"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto py-4 space-y-4">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2.5 text-xs text-error"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span className="min-w-0 break-words">
                Could not read the Workstation Context: {error}
                {response ? " The last successful reading is shown below." : ""}
              </span>
            </div>
          )}
          {response ? (
            <SandboxContextView response={response} onCopy={(text, label) => void copy(text, label)} />
          ) : loading && !error ? (
            <div className="py-10 flex flex-col items-center justify-center gap-2 text-xs text-muted">
              <Loader2 className="w-5 h-5 animate-spin text-primary" />
              <span>Reading the Workstation Context from the sandbox...</span>
            </div>
          ) : null}
        </div>

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 sm:gap-3 pt-3 sm:pt-4 border-t border-hairline flex-shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="w-full sm:w-auto px-4 py-2.5 sm:py-2 rounded-lg bg-surface-soft hover:bg-surface-card border border-hairline text-sm text-ink"
          >
            Close
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={refresh}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-4 py-2.5 sm:py-2 rounded-lg bg-primary hover:bg-primary-active text-sm font-medium text-on-primary shadow-sm disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            <span>Refresh</span>
          </button>
        </div>
      </div>
    </div>
  );
}
