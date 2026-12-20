"use client";

import { useState } from "react";
import {
  ArrowUpRight,
  CircleAlert,
  CircleDashed,
  LoaderCircle,
  Play,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useAutomationInbox, useAutomations, useIssueWorkspace } from "@/hooks/use-dashboard";
import {
  AUTOMATION_PROVIDERS,
  OPTION_LABELS,
  PROVIDER_LABELS,
  setAutomationReasoningOption,
  switchAutomationModel,
  switchAutomationProvider,
  type AutomationModelChoice,
  type AutomationSelection,
  type AutomationSignIn,
} from "@/lib/dashboard/automations";
import { SignInSelect } from "@/components/sign-ins/sign-in-select";
import { choiceOf, signInIdOf } from "@/lib/sign-ins/selection";
import {
  canRestartRun,
  canResumePublication,
  canResumeRun,
  implementationQuestions,
  implementationReady,
  implementationStage,
  implementationStages,
  isImplementationRunActive,
  planSubtasks,
  runSurvivalLabel,
  type ImplementationPendingInput,
  type ImplementationRun,
  type SessionProgress,
  type VerificationSession,
} from "@/lib/dashboard/issue-workspace";

const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const button =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-45";
const primary =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-on-primary disabled:cursor-not-allowed disabled:opacity-45";
const select = "w-full rounded-lg border border-hairline bg-canvas px-2.5 py-2 text-sm";
const field = "w-full rounded-lg border border-hairline bg-canvas p-3 text-sm";

function timestamp(value: string | null | undefined) {
  if (!value || Number.isNaN(new Date(value).getTime())) return "Unknown";
  return `${new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value))} UTC`;
}

/** Switching Provider starts on Automatic, so the Sign-in is whichever of that Provider is eligible when the run starts. */
function selectionFor(
  provider: AutomationSelection["provider"],
  models: AutomationModelChoice[],
): AutomationSelection {
  const patch = switchAutomationProvider(provider, models);
  return {
    provider,
    model: patch.model ?? "",
    sign_in_id: null,
    options: patch.options ?? {},
  };
}

export function ImplementationModelPicker({
  role,
  selection,
  models,
  signIns,
  onChange,
}: {
  role: "orchestrator" | "subagent";
  selection: AutomationSelection | null;
  models: AutomationModelChoice[];
  signIns: AutomationSignIn[];
  onChange: (selection: AutomationSelection) => void;
}) {
  const label = role === "orchestrator" ? "Orchestrator" : "Subagent";
  const choice = selection
    ? models.find(
        (model) =>
          model.provider === selection.provider &&
          model.model === selection.model,
      )
    : undefined;
  const signInOptions = selection
    ? signIns.filter((signIn) => signIn.provider === selection.provider)
    : [];
  const reasoningValue = choice
    ? String(selection?.options[choice.option_key] ?? choice.default_option)
    : "";
  return (
    <fieldset className="space-y-3 rounded-xl border border-hairline bg-canvas p-3">
      <legend className="px-1 text-sm font-semibold">{label} Model</legend>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="space-y-1 text-xs text-muted">
          Provider
          <select
            aria-label={`${label} Provider`}
            className={select}
            value={selection?.provider ?? ""}
            disabled={!models.length}
            onChange={(event) =>
              onChange(
                selectionFor(
                  event.target.value as AutomationSelection["provider"],
                  models,
                ),
              )
            }
          >
            <option value="">Select a Provider</option>
            {AUTOMATION_PROVIDERS.map((provider) => (
              <option key={provider} value={provider}>
                {PROVIDER_LABELS[provider]}
              </option>
            ))}
          </select>
        </label>
        <div className="space-y-1 text-xs text-muted">
          <SignInSelect
            id={`${role}-implementation-sign-in`}
            label="Sign-in"
            providerTitle={selection ? (PROVIDER_LABELS[selection.provider] ?? selection.provider) : "Provider"}
            entries={selection ? signInOptions : null}
            pendingLabel={selection ? "Checking Sign-ins…" : "Select a Provider first"}
            value={choiceOf(selection?.sign_in_id)}
            disabled={!selection}
            onChange={(choice) => selection && onChange({ ...selection, sign_in_id: signInIdOf(choice) })}
          />
        </div>
        <label className="space-y-1 text-xs text-muted">
          Model
          <select
            aria-label={`${label} model`}
            className={select}
            value={selection?.model ?? ""}
            disabled={!selection}
            onChange={(event) =>
              selection &&
              onChange({
                ...selection,
                ...switchAutomationModel(
                  selection.provider,
                  event.target.value,
                  models,
                ),
              })
            }
          >
            <option value="">Select a model</option>
            {models
              .filter((model) => model.provider === selection?.provider)
              .map((model) => (
                <option key={model.model} value={model.model}>
                  {model.label}
                </option>
              ))}
          </select>
        </label>
        <label className="space-y-1 text-xs text-muted">
          {choice ? OPTION_LABELS[choice.option_key] ?? "Reasoning" : "Reasoning"}
          <select
            aria-label={`${label} reasoning`}
            className={select}
            value={reasoningValue}
            disabled={!choice}
            onChange={(event) =>
              selection &&
              choice &&
              onChange({
                ...selection,
                options: setAutomationReasoningOption(
                  selection,
                  choice,
                  event.target.value,
                ),
              })
            }
          >
            <option value="">Select reasoning</option>
            {(choice?.options ?? []).map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
      </div>
    </fieldset>
  );
}

export function ImplementationForm({
  session,
  submitting,
  error,
  onStart,
}: {
  session: VerificationSession;
  submitting: boolean;
  error: string;
  onStart: (
    orchestrator: AutomationSelection,
    subagent: AutomationSelection,
    brief: string,
  ) => void;
}) {
  const automations = useAutomations();
  const inbox = useAutomationInbox();
  const savedSubagent = inbox.settings?.subagent ?? null;
  const [orchestrator, setOrchestrator] = useState<AutomationSelection | null>(
    session.model ?? null,
  );
  const [subagentChoice, setSubagent] = useState<AutomationSelection | null>(
    null,
  );
  const subagent = subagentChoice ?? savedSubagent;
  const [brief, setBrief] = useState("");
  const ready = implementationReady(
    orchestrator,
    subagent,
    automations.models,
    automations.signIns,
  );
  return (
    <form
      className="space-y-4"
      aria-label="Implementation setup"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && orchestrator && subagent && !submitting) {
          onStart(orchestrator, subagent, brief.trim());
        }
      }}
    >
      <p className="text-sm text-muted">
        Both roles are required. The reviewed Issue model prefills the orchestrator,
        and the repository settings prefill the subagent when one is saved. Both
        remain editable, and a selected model is never substituted silently.
      </p>
      <ImplementationModelPicker
        role="orchestrator"
        selection={orchestrator}
        models={automations.models}
        signIns={automations.signIns}
        onChange={setOrchestrator}
      />
      <ImplementationModelPicker
        role="subagent"
        selection={subagent}
        models={automations.models}
        signIns={automations.signIns}
        onChange={setSubagent}
      />
      <label className="block space-y-1 text-xs text-muted">
        Implementation brief (optional)
        <textarea
          aria-label="Implementation brief"
          className={field}
          rows={3}
          value={brief}
          onChange={(event) => setBrief(event.target.value)}
          placeholder="Add instructions beyond the reviewed findings and answers."
        />
      </label>
      {error && (
        <p role="alert" className="text-sm text-error">
          {error}
        </p>
      )}
      {!ready && (
        <p className="text-xs text-muted">
          Start implementation is disabled until both the Orchestrator Model and the
          Subagent Model have a supported Provider, Sign-in, model, and reasoning choice.
        </p>
      )}
      <button type="submit" className={primary} disabled={!ready || submitting}>
        {submitting ? (
          <LoaderCircle className="h-4 w-4 animate-spin" />
        ) : (
          <Play className="h-4 w-4" />
        )}
        {submitting ? "Starting…" : "Start implementation"}
      </button>
    </form>
  );
}

function questionValue(
  answers: Record<string, string>,
  requestId: string,
  question: ImplementationPendingInput,
) {
  return answers[`${requestId}:${question.question_id ?? question.id}`] ?? "";
}

function ImplementationQuestions({
  run,
  busy,
  onAnswer,
}: {
  run: ImplementationRun;
  busy: boolean;
  onAnswer: (requestId: string, answers: Record<string, string>) => void;
}) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const questions = implementationQuestions(run);
  const groups = new Map<string, ImplementationPendingInput[]>();
  for (const question of questions) {
    groups.set(question.id, [...(groups.get(question.id) ?? []), question]);
  }
  if (!groups.size) return null;
  return (
    <div className="space-y-3" aria-label="Implementation questions">
      <h3 className="text-sm font-semibold">Implementation questions</h3>
      {[...groups].map(([requestId, rows]) => {
        const ready =
          rows.every(
            (question) =>
              question.required === false ||
              questionValue(answers, requestId, question).trim(),
          ) &&
          rows.some((question) =>
            questionValue(answers, requestId, question).trim(),
          );
        return (
          <form
            key={requestId}
            className="space-y-3 rounded-xl border border-hairline bg-canvas p-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (!ready || busy) return;
              onAnswer(
                requestId,
                Object.fromEntries(
                  rows
                    .filter((question) =>
                      questionValue(answers, requestId, question).trim(),
                    )
                    .map((question) => [
                      question.question_id ?? question.id,
                      questionValue(answers, requestId, question),
                    ]),
                ),
              );
            }}
          >
            {rows.map((question) => {
              const key = `${requestId}:${question.question_id ?? question.id}`;
              return (
                <fieldset key={key} className="space-y-2">
                  <legend className="text-sm font-medium">
                    {question.header || question.question}
                  </legend>
                  {question.header && (
                    <p className="text-sm">{question.question}</p>
                  )}
                  {question.options?.map((option) => (
                    <label key={option.label} className="flex items-start gap-2 text-sm">
                      <input
                        type="radio"
                        className="mt-1"
                        name={key}
                        value={option.label}
                        checked={
                          questionValue(answers, requestId, question) ===
                          option.label
                        }
                        onChange={() =>
                          setAnswers((current) => ({
                            ...current,
                            [key]: option.label,
                          }))
                        }
                      />
                      <span>
                        {option.label}
                        {option.description && (
                          <span className="block text-xs text-muted">
                            {option.description}
                          </span>
                        )}
                      </span>
                    </label>
                  ))}
                  <label className="block text-sm">
                    {question.options?.length
                      ? "Or write your own answer"
                      : "Your answer"}
                    <textarea
                      className={`${field} mt-1`}
                      rows={2}
                      aria-label={`Implementation answer for ${question.question}`}
                      value={questionValue(answers, requestId, question)}
                      onChange={(event) =>
                        setAnswers((current) => ({
                          ...current,
                          [key]: event.target.value,
                        }))
                      }
                    />
                  </label>
                </fieldset>
              );
            })}
            <button type="submit" className={button} disabled={busy || !ready}>
              {busy ? "Sending…" : "Send answer"}
            </button>
          </form>
        );
      })}
    </div>
  );
}

function runErrorHeading(status: string | null | undefined) {
  if (status === "needs_decision") return "Decision needed";
  if (status === "quota_blocked") return "Quota blocked";
  if (status === "cancelled") return "Implementation cancelled";
  if (status === "partial") return "Partial completion";
  if (status === "interrupted") return "Implementation interrupted";
  return "Implementation failed";
}

function RunRecoveryNotice({ run }: { run: ImplementationRun | null }) {
  if (!run) return null;
  const hasFacts =
    run.status === "interrupted" ||
    run.checkout_survived !== null &&
      run.checkout_survived !== undefined ||
    run.conversation_survived !== null &&
      run.conversation_survived !== undefined ||
    Boolean(run.artifact_path) ||
    Boolean(run.abandoned_at) ||
    Boolean(run.restart_of);
  if (!hasFacts) return null;
  return (
    <div
      role="status"
      aria-label="Run recovery"
      className="space-y-1 rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs"
    >
      <p className="text-sm font-semibold">Runtime survival and recovery</p>
      {(run.checkout_survived !== null &&
        run.checkout_survived !== undefined) ||
      (run.conversation_survived !== null &&
        run.conversation_survived !== undefined) ? (
        <p>
          Checkout: {runSurvivalLabel(run.checkout_survived)} · T3 conversation:{" "}
          {runSurvivalLabel(run.conversation_survived)}
        </p>
      ) : null}
      {run.execution_location === "sandbox" && (
        <p>
          Sandbox execution: {run.sandbox_name || run.sandbox_id || "unrecorded"}
          {run.sandbox_profile ? ` (${run.sandbox_profile})` : ""}
        </p>
      )}
      {run.artifact_path && (
        <p className="break-all">
          Preserved host bundle: <code className="font-mono">{run.artifact_path}</code>
        </p>
      )}
      {run.restart_of && (
        <p>
          Restarted from run <code className="font-mono">{run.restart_of}</code>;
          publication identity and receipts are preserved.
        </p>
      )}
      {run.abandoned_at && (
        <p>
          Automation-owned runtime resources were marked abandoned; host artifacts
          were retained.
        </p>
      )}
    </div>
  );
}

function commentLabel(
  run: ImplementationRun | null,
  publication: SessionProgress["publication"],
) {
  const state = publication?.comment_state ?? run?.comment_state;
  if (state === "commented") return "Completion comment posted";
  if (state === "comment_intent") return "Posting the completion comment…";
  if (state) return "Completion comment not confirmed";
  return "No completion comment is confirmed yet.";
}

function ImplementationProgress({
  progress,
  progressError,
  implementationError,
  answering,
  resuming,
  resumingRun,
  restartingRun,
  onAnswer,
  onResume,
  onResumeRun,
  onRestartRun,
}: {
  progress: SessionProgress;
  progressError: string;
  implementationError: string;
  answering: boolean;
  resuming: boolean;
  resumingRun: boolean;
  restartingRun: boolean;
  onAnswer: (requestId: string, answers: Record<string, string>) => void;
  onResume: (runId: string) => void;
  onResumeRun: (runId: string) => void;
  onRestartRun: (runId: string) => void;
}) {
  const run = progress.run;
  const session = progress.session;
  const stage = implementationStage(run?.status);
  const stages = implementationStages();
  const subtasks = planSubtasks(run);
  return (
    <section className={`${card} space-y-4`} aria-label="Implementation progress">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold">
            <ShieldCheck className="h-4 w-4" />
            Implementation progress
          </h2>
          <p className="mt-1 text-xs text-muted">
            The run continues on the Factory Host when this page is closed.
          </p>
        </div>
        <span className="rounded-full border border-hairline bg-canvas px-2.5 py-1 text-xs font-semibold">
          {run ? run.status.replaceAll("_", " ") : session.state}
        </span>
      </div>

      {progressError && (
        <div role="alert" className="rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm">
          <p className="flex items-center gap-2 font-semibold">
            <CircleAlert className="h-4 w-4" />
            Progress could not be refreshed
          </p>
          <p className="mt-1">{progressError}</p>
          <p className="mt-1 text-xs text-muted">
            The last known run state is still shown; this is a status read problem, not
            a confirmed run failure.
          </p>
        </div>
      )}

      {implementationError && (
        <p role="alert" className="text-sm text-error">
          {implementationError}
        </p>
      )}

      <ol aria-label="Implementation lifecycle" className="grid gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {stages.map((item, index) => {
          const current = index === stage.index;
          return (
            <li
              key={item.key}
              aria-current={current ? "step" : undefined}
              className={`rounded-xl border px-2.5 py-2 text-xs ${
                current
                  ? "border-primary/40 bg-primary/10 font-semibold text-primary-active"
                  : index < stage.index
                    ? "border-success/30 bg-success/10 text-success"
                    : "border-hairline bg-canvas text-muted"
              }`}
            >
              {item.label}
            </li>
          );
        })}
      </ol>

      {run?.error && (
        <div role="alert" className="rounded-xl border border-error/40 bg-error/5 p-3 text-sm text-error">
          <p className="flex items-center gap-2 font-semibold">
            <CircleAlert className="h-4 w-4" />
            {runErrorHeading(run?.status)}
          </p>
          <p className="mt-1">{run.error}</p>
        </div>
      )}

      <RunRecoveryNotice run={run} />

      {run?.summary && <p className="text-sm leading-6">{run.summary}</p>}

      {run?.failed_stage && (
        <p className="text-xs font-medium text-error">
          Failed stage: {run.failed_stage}
        </p>
      )}

      {!!run?.verification?.length && (
        <div>
          <h3 className="text-sm font-semibold">Required checks</h3>
          <ul aria-label="Required checks" className="mt-1 space-y-1 text-xs">
            {run.verification.map((check, index) => (
              <li
                key={`${index}-${check.command?.join(" ") ?? "check"}`}
                className={check.exit_code === 0 ? "text-success" : "text-error"}
              >
                {check.command?.join(" ") || "Required check"} —{" "}
                {check.exit_code === 0
                  ? "passed"
                  : `failed (exit ${check.exit_code})`}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid gap-1 text-xs text-muted sm:grid-cols-2">
        <span>Queued {timestamp(run?.started_at)}</span>
        <span>Finished {timestamp(run?.finished_at)}</span>
      </div>

      {run && (
        <>
          <div>
            <h3 className="text-sm font-semibold">Plan and subagents</h3>
            {subtasks.length ? (
              <ul aria-label="Implementation plan" className="mt-2 space-y-2">
                {subtasks.map((subtask) => (
                  <li
                    key={subtask.id}
                    className="rounded-xl border border-hairline bg-canvas p-3 text-sm"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{subtask.title}</span>
                      <span className="rounded-full border border-hairline px-2 py-0.5 text-[11px] text-muted">
                        {subtask.status}
                      </span>
                      {subtask.provider && (
                        <span className="text-xs text-muted">
                          {subtask.provider} · {subtask.model}
                        </span>
                      )}
                    </div>
                    {!!subtask.depends_on?.length && (
                      <p className="mt-1 text-xs text-muted">
                        Depends on {subtask.depends_on.join(", ")}
                      </p>
                    )}
                    {subtask.summary && (
                      <p className="mt-1 text-xs text-muted">{subtask.summary}</p>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 flex items-center gap-2 text-sm text-muted">
                <CircleDashed className="h-4 w-4" />
                The orchestrator has not published a plan yet.
              </p>
            )}
          </div>

          <ImplementationQuestions
            run={run}
            busy={answering}
            onAnswer={onAnswer}
          />
        </>
      )}

      <section aria-label="Publication" className="space-y-1 text-sm">
        <h3 className="font-semibold">Publication</h3>
        {run?.pr_url || progress.publication?.pr_url ? (
          <a
            className="inline-flex items-center gap-1 text-primary-active underline"
            href={(run?.pr_url ?? progress.publication?.pr_url) as string}
            target="_blank"
            rel="noreferrer"
          >
            Open pull request
            <ArrowUpRight className="h-3.5 w-3.5" />
          </a>
        ) : (
          <p className="text-muted">
            No pull request is confirmed yet. Publication results appear here after the
            required checks pass.
          </p>
        )}
        {progress.publication?.state && (
          <p className="text-xs text-muted">
            Publication receipt: {progress.publication.state}
          </p>
        )}
        <p className="text-xs text-muted">
          {commentLabel(run, progress.publication)}
          {progress.publication?.comment_url && (
            <>
              {" · "}
              <a
                className="text-primary-active underline"
                href={progress.publication.comment_url}
                target="_blank"
                rel="noreferrer"
              >
                Open completion comment
              </a>
            </>
          )}
        </p>
        {canResumePublication(run) && (
          <button
            type="button"
            className={button}
            disabled={resuming}
            onClick={() => run && onResume(run.id)}
          >
            <RefreshCw className={`h-4 w-4 ${resuming ? "animate-spin" : ""}`} />
            {resuming ? "Resuming…" : "Resume completion comment"}
          </button>
        )}
        {run?.status === "partial" && (
          <p className="text-xs text-muted">
            Resume posts only the missing completion comment. It never reruns
            implementation or creates another pull request or comment.
          </p>
        )}
        {run && (canResumeRun(run) || canRestartRun(run)) && (
          <div
            aria-label="Run recovery controls"
            className="mt-2 space-y-2 rounded-xl border border-hairline bg-canvas p-3"
          >
            <h3 className="font-semibold">Recovery</h3>
            <div className="flex flex-wrap gap-2">
              {canResumeRun(run) && !canResumePublication(run) && (
                <button
                  type="button"
                  className={button}
                  disabled={resumingRun || restartingRun}
                  onClick={() => onResumeRun(run.id)}
                >
                  <RefreshCw
                    className={`h-4 w-4 ${resumingRun ? "animate-spin" : ""}`}
                  />
                  {resumingRun ? "Resuming…" : "Resume"}
                </button>
              )}
              {canRestartRun(run) && (
                <button
                  type="button"
                  className={button}
                  disabled={restartingRun || resumingRun}
                  onClick={() => onRestartRun(run.id)}
                >
                  <RefreshCw
                    className={`h-4 w-4 ${restartingRun ? "animate-spin" : ""}`}
                  />
                  {restartingRun ? "Restarting…" : "Restart"}
                </button>
              )}
            </div>
            <p className="text-xs text-muted">
              Resume verifies the sandbox identity, automation checkout, and T3
              thread before continuing. Restart rebuilds the checkout from the
              preserved host bundle or recorded base while keeping publication
              identity, receipts, and idempotent publication.
            </p>
          </div>
        )}
      </section>

      {run && isImplementationRunActive(run) && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted">
          <LoaderCircle className="h-3.5 w-3.5 animate-spin" />
          The implementation run is active.
        </p>
      )}

      <details>
        <summary className="cursor-pointer text-sm">Implementation logs</summary>
        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-xs">
          {run?.logs?.join("\n") || "No logs recorded yet."}
        </pre>
      </details>
    </section>
  );
}

export default function IssueImplementationPanel({
  session,
}: {
  session: VerificationSession;
}) {
  const workspace = useIssueWorkspace();
  const [open, setOpen] = useState(false);
  const progress = workspace.progress;
  const hasLinkedRun = Boolean(session.run_id || progress?.run);
  const visibleProgress =
    hasLinkedRun && progress?.session.id === session.id ? progress : null;
  if (hasLinkedRun) {
    return (
      <ImplementationProgress
        progress={
          visibleProgress ?? {
            session,
            run: null,
            publication: null,
          }
        }
        progressError={workspace.progressError}
        implementationError={workspace.implementationError}
        answering={workspace.implementationAnswering}
        resuming={workspace.resumingPublication}
        resumingRun={workspace.resumingRun}
        restartingRun={workspace.restartingRun}
        onAnswer={(requestId, answers) => {
          const runId = visibleProgress?.run?.id;
          if (runId) {
            void workspace.answerImplementation(runId, requestId, answers);
          }
        }}
        onResume={(runId) => void workspace.resumePublication(runId)}
        onResumeRun={(runId) => void workspace.resumeRun(runId)}
        onRestartRun={(runId) => void workspace.restartRun(runId)}
      />
    );
  }
  if (session.state !== "ready") return null;
  return (
    <section className={`${card} space-y-4`} aria-label="Implement Issue">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Implement Issue</h2>
          <p className="mt-1 text-xs text-muted">
            Explicitly authorize this reviewed Issue. This does not require the
            ready-for-agent label, but every other automation guard still applies.
          </p>
        </div>
        <button
          type="button"
          className={button}
          aria-expanded={open}
          aria-controls="implementation-setup"
          onClick={() => setOpen((current) => !current)}
        >
          <Play className="h-4 w-4" />
          {open ? "Hide implementation setup" : "Implement"}
        </button>
      </div>
      {open && (
        <div id="implementation-setup">
          <ImplementationForm
            session={session}
            submitting={workspace.implementing}
            error={workspace.implementationError}
            onStart={(orchestrator, subagent, brief) => {
              void workspace.implement(
                session.id,
                orchestrator,
                subagent,
                brief || undefined,
              );
            }}
          />
        </div>
      )}
    </section>
  );
}
