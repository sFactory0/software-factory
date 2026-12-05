"use client";

import { useState } from "react";
import type { AutomationRunDetail, PendingInput } from "@/lib/dashboard/automation-inbox";

const button = "inline-flex min-h-10 items-center justify-center rounded-lg border border-hairline px-3 py-2 text-sm disabled:opacity-45";
const field = "w-full rounded-lg border border-hairline bg-canvas p-3 text-sm text-ink";

export default function AutomationRunDetails({ run, busy, onAnswer, onCancel }: {
  run: AutomationRunDetail;
  busy: boolean;
  onAnswer: (requestId: string, answers: Record<string, string>) => Promise<void>;
  onCancel: () => Promise<void>;
}) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const groups = new Map<string, PendingInput[]>();
  for (const question of run.pending_inputs ?? []) {
    if (question.state && question.state !== "pending") continue;
    groups.set(question.id, [...(groups.get(question.id) ?? []), question]);
  }
  const waiting = run.status === "awaiting_input";
  const cancellable = ["queued", "preparing", "running", "checking", "publishing", "awaiting_input"].includes(run.status);
  return <section className="space-y-4 rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm" aria-label={`Run ${run.id.slice(0, 8)} details`}>
    <header>
      <p className="text-xs font-semibold uppercase tracking-wide text-primary-active">{waiting ? "Operator input needed" : "Run details"}</p>
      <h2 className="mt-1 font-semibold">{run.issue?.number ? `#${run.issue.number} · ` : ""}{run.status.replaceAll("_", " ")}</h2>
      {waiting && <p className="mt-1 text-sm text-muted">The execution deadline is paused while you answer. Other queued work can proceed.</p>}
      {run.remaining_seconds != null && <p className="mt-1 text-xs text-muted">{Math.ceil(run.remaining_seconds / 60)} minutes of execution budget remain.</p>}
    </header>
    {run.summary && <p className="whitespace-pre-wrap break-words text-sm">{run.summary}</p>}
    {run.error && <p className="whitespace-pre-wrap break-words text-sm text-error">{run.error}</p>}
    {waiting && [...groups].map(([requestId, questions]) => {
      const valueFor = (question: PendingInput) => answers[`${requestId}:${question.question_id ?? question.id}`] ?? "";
      const ready = questions.every((question) => question.required === false || valueFor(question).trim()) && questions.some((question) => valueFor(question).trim());
      return <form key={requestId} className="space-y-4" onSubmit={(event) => {
        event.preventDefault();
        if (ready && !busy) void onAnswer(requestId, Object.fromEntries(questions
          .filter((question) => valueFor(question).trim())
          .map((question) => [question.question_id ?? question.id, valueFor(question)])));
      }}>
        {questions.map((question) => {
          const key = `${requestId}:${question.question_id ?? question.id}`;
          return <fieldset key={key} className="space-y-3 rounded-xl border border-hairline p-3">
            <legend className="px-1 text-sm font-medium">{question.header || question.question}</legend>
            {question.header && <p className="text-sm">{question.question}</p>}
            {question.options?.map((option) => <label key={option.label} className="flex min-h-10 items-start gap-2 text-sm">
              <input type="radio" className="mt-1" name={key} value={option.label} checked={valueFor(question) === option.label}
                onChange={() => setAnswers((current) => ({ ...current, [key]: option.label }))} />
              <span>{option.label}{option.description && <span className="block text-xs text-muted">{option.description}</span>}</span>
            </label>)}
            <label className="block text-sm">{question.options?.length ? "Or write your own answer" : "Your answer"}
              <textarea className={`${field} mt-1`} rows={3} value={valueFor(question)} aria-label={question.question}
                onChange={(event) => setAnswers((current) => ({ ...current, [key]: event.target.value }))} />
            </label>
          </fieldset>;
        })}
        <button type="submit" className={`${button} bg-primary font-semibold text-on-primary`} disabled={busy || !ready}>{busy ? "Saving answer…" : questions.length > 1 ? "Send answers" : "Send answer"}</button>
      </form>;
    })}
    {!!run.input_answers?.length && <div className="space-y-2">
      <h3 className="text-sm font-medium">Your saved answers</h3>
      {run.input_answers.map((answer, index) => <div key={index} className="rounded-lg bg-canvas p-3 text-sm">
        {Object.entries(typeof answer.answers === "object" && answer.answers ? answer.answers : { answer: answer.answers }).map(([key, value]) =>
          <p key={key} className="whitespace-pre-wrap break-words">{String(value)}</p>)}
      </div>)}
    </div>}
    <details><summary className="cursor-pointer text-sm">Run logs</summary><pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-xs">{run.logs?.join("\n") || "No logs recorded yet."}</pre></details>
    {cancellable && <button type="button" className={button} onClick={() => void onCancel()}>Cancel run</button>}
  </section>;
}
