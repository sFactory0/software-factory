"use client";

import { useEffect, useRef, useState } from "react";
import {
  RESOLUTION_NOTE_MAX_LENGTH,
  resolutionNoteLength,
  type AgentFeedbackReport,
  type AgentFeedbackTriageStatus,
} from "@/lib/dashboard/agent-feedback";
import { primaryControl, quietControl } from "./classes";

const COPY: Record<AgentFeedbackTriageStatus, { title: string; placeholder: string; action: string }> = {
  resolved: {
    title: "Resolve report",
    placeholder: "What changed, or where the fix lives.",
    action: "Resolve report",
  },
  dismissed: {
    title: "Dismiss report",
    placeholder: "Why no change is needed.",
    action: "Dismiss report",
  },
};

/**
 * Asks for the required resolution note before a report is resolved or dismissed. `onSubmit`
 * resolves with an error message to show here, or with null once the report is triaged.
 */
export function TriageDialog({
  report,
  status,
  onSubmit,
  onCancel,
}: {
  report: AgentFeedbackReport;
  status: AgentFeedbackTriageStatus;
  onSubmit: (note: string) => Promise<string | null>;
  onCancel: () => void;
}) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const noteField = useRef<HTMLTextAreaElement | null>(null);
  const copy = COPY[status];
  const length = resolutionNoteLength(note);

  useEffect(() => {
    noteField.current?.focus();
  }, []);

  useEffect(() => {
    function handleKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape" && !submitting) onCancel();
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onCancel, submitting]);

  async function submit() {
    if (submitting) return;
    setSubmitting(true);
    setError(null);
    const failure = await onSubmit(note);
    setSubmitting(false);
    if (failure) setError(failure);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="agent-feedback-triage-title"
      className="fixed inset-0 z-50 overflow-y-auto bg-ink/50 backdrop-blur-xs flex items-end sm:items-center justify-center p-2 sm:p-4"
      onClick={() => {
        if (!submitting) onCancel();
      }}
    >
      <form
        noValidate
        className="bg-canvas border border-hairline rounded-2xl max-w-lg w-full p-4 sm:p-6 shadow-2xl space-y-4"
        onClick={(evt) => evt.stopPropagation()}
        onSubmit={(evt) => {
          evt.preventDefault();
          void submit();
        }}
      >
        <div className="space-y-1 min-w-0">
          <h3 id="agent-feedback-triage-title" className="text-base font-semibold text-ink">
            {copy.title}
          </h3>
          <p className="text-xs text-muted break-words">{report.title}</p>
        </div>

        <div className="space-y-1.5">
          <label htmlFor="agent-feedback-triage-note" className="block text-xs font-semibold text-ink">
            Resolution note
          </label>
          <textarea
            id="agent-feedback-triage-note"
            ref={noteField}
            rows={5}
            value={note}
            onChange={(evt) => setNote(evt.target.value)}
            placeholder={copy.placeholder}
            aria-invalid={error ? true : undefined}
            aria-describedby="agent-feedback-triage-count"
            className="w-full bg-canvas border border-hairline focus:border-primary rounded-xl px-3.5 py-2.5 text-base sm:text-sm text-ink placeholder:text-muted-soft focus:outline-none resize-y"
          />
        </div>

        <div className="flex items-start justify-between gap-3 text-xs">
          <p className="text-error break-words min-w-0" role={error ? "alert" : undefined}>
            {error ?? ""}
          </p>
          <span
            id="agent-feedback-triage-count"
            className={`flex-shrink-0 ${length > RESOLUTION_NOTE_MAX_LENGTH ? "text-error" : "text-muted"}`}
          >
            {`${length} / ${RESOLUTION_NOTE_MAX_LENGTH}`}
          </span>
        </div>

        <div className="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 pt-2 border-t border-hairline">
          <button type="button" disabled={submitting} onClick={onCancel} className={quietControl}>
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className={status === "resolved" ? primaryControl : quietControl}
          >
            {submitting ? "Saving..." : copy.action}
          </button>
        </div>
      </form>
    </div>
  );
}
