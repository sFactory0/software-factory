"use client";

import { useState } from "react";
import { CircleAlert, LoaderCircle, RefreshCw, SearchCheck } from "lucide-react";
import { useAutomations, useIssueWorkspace } from "@/hooks/use-dashboard";
import {
  AUTOMATION_PROVIDERS,
  OPTION_LABELS,
  PROVIDER_LABELS,
  addAutomationModel,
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
  canRestartVerification,
  currentRound,
  isVerificationActive,
  type VerificationEvidence,
  type VerificationSession,
} from "@/lib/dashboard/issue-workspace";
import {
  OperatorQuestionForm,
  VerificationRoundAnswers,
  VerificationRoundHistory,
} from "@/components/issue-verification-rounds";
import IssueImplementationPanel from "@/components/issue-implementation-panel";

const card = "rounded-2xl border border-hairline bg-surface-card p-4 shadow-sm";
const button =
  "inline-flex items-center justify-center gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 text-sm font-medium hover:bg-surface-soft disabled:cursor-not-allowed disabled:opacity-45";
const select =
  "w-full rounded-lg border border-hairline bg-canvas px-2.5 py-2 text-sm";

function timestamp(value: string | null | undefined) {
  if (!value || Number.isNaN(new Date(value).getTime())) return "Unknown";
  return `${new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC",
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value))} UTC`;
}

function stateClass(state: string) {
  if (state === "ready") return "border-success/30 bg-success/10 text-success";
  if (
    state === "failed" ||
    state === "quota_blocked" ||
    state === "needs_decision" ||
    state === "partial"
  ) {
    return "border-error/40 bg-error/5 text-error";
  }
  if (state === "completed") return "border-success/30 bg-success/10 text-success";
  if (
    state === "cancelled" ||
    state === "implementing" ||
    state === "checking" ||
    state === "publishing"
  ) {
    return "border-hairline bg-surface-soft text-muted";
  }
  return "border-warning/30 bg-warning/10 text-warning";
}

const STATE_LABELS: Record<string, string> = {
  queued: "Queued",
  preparing: "Preparing",
  verifying: "Verifying",
  awaiting_answers: "Answers required",
  ready: "Findings ready",
  needs_decision: "Decision needed",
  quota_blocked: "Quota blocked",
  failed: "Failed",
  cancelled: "Cancelled",
  implementing: "Implementing",
  checking: "Checking",
  publishing: "Publishing",
  completed: "Completed",
  partial: "Partially published",
};

/** The first model choice the review can start with: Automatic on the first Provider that has a usable Sign-in. */
function defaultSelection(
  models: AutomationModelChoice[],
  signIns: AutomationSignIn[],
): AutomationSelection | null {
  return addAutomationModel([], models, signIns)[0] ?? null;
}

function EvidenceList({ evidence }: { evidence: VerificationEvidence[] }) {
  return (
    <ul aria-label="Verification evidence" className="space-y-2">
      {evidence.map((item, index) => (
        <li
          key={`${item.file}-${index}`}
          className="rounded-xl border border-hairline bg-canvas p-3 text-sm"
        >
          <p className="font-mono text-xs text-primary-active">
            {item.file}
            {item.lines ? `:${item.lines}` : ""}
          </p>
          {item.note && <p className="mt-1 text-muted">{item.note}</p>}
          {item.code && (
            <pre className="mt-2 overflow-auto whitespace-pre-wrap rounded-lg bg-surface-soft p-2 text-xs">
              {item.code}
            </pre>
          )}
        </li>
      ))}
    </ul>
  );
}

function errorHeading(session: VerificationSession) {
  if (session.history_lost) return "Previous history lost";
  if (session.failure_stage === "preparation") return "Preparation failed";
  if (session.state === "failed") return "Review failed";
  if (session.state === "needs_decision") return "Decision needed";
  if (session.state === "quota_blocked") return "Quota blocked";
  if (session.state === "cancelled") return "Review cancelled";
  return "Review error";
}

function survivalLabel(value: boolean | null | undefined) {
  if (value === true) return "survived";
  if (value === false) return "lost";
  return "not checked";
}

function VerificationRecoveryNotice({ session }: { session: VerificationSession }) {
  const hasFacts =
    session.checkout_survived !== null &&
      session.checkout_survived !== undefined ||
    session.conversation_survived !== null &&
      session.conversation_survived !== undefined ||
    Boolean(session.artifact_path) ||
    Boolean(session.abandoned_at) ||
    Boolean(session.restart_pending || session.restarted_at) ||
    Boolean(session.previous_session_id || session.history_lost);
  if (!hasFacts) return null;
  return (
    <div
      role="status"
      aria-label="Verification runtime recovery"
      className="space-y-2 rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs"
    >
      <p className="text-sm font-semibold">Runtime survival and recovery</p>
      {(session.previous_session_id || session.history_lost) && (
        <p>
          Previous verification history
          {session.previous_session_id ? ` (${session.previous_session_id})` : ""} was
          lost and could not be rebuilt from host artifacts; this is a new session
          without its earlier rounds or findings.
        </p>
      )}
      {(session.checkout_survived !== null &&
        session.checkout_survived !== undefined) ||
      (session.conversation_survived !== null &&
        session.conversation_survived !== undefined) ? (
        <p>
          Checkout: {survivalLabel(session.checkout_survived)} · T3 conversation:{" "}
          {survivalLabel(session.conversation_survived)}
        </p>
      ) : null}
      {session.execution_location === "sandbox" && (
        <p>
          Sandbox execution: {session.sandbox_name || session.sandbox_id || "unrecorded"}
          {session.sandbox_profile ? ` (${session.sandbox_profile})` : ""}
        </p>
      )}
      {session.artifact_path && (
        <p className="break-all">
          Preserved host bundle: <code className="font-mono">{session.artifact_path}</code>
        </p>
      )}
      {session.restarted_at && (
        <p>Runtime restarted {timestamp(session.restarted_at)}.</p>
      )}
      {session.restart_pending && (
        <p>The verification runtime will be rebuilt from the recorded main commit.</p>
      )}
      {session.abandoned_at && (
        <p>
          Automation-owned runtime resources were marked abandoned; host artifacts
          were retained.
        </p>
      )}
    </div>
  );
}

export default function IssueVerificationPanel({
  repo,
  number,
  preferred = null,
}: {
  repo: string;
  number: number;
  preferred?: AutomationSelection | null;
}) {
  const workspace = useIssueWorkspace();
  const automations = useAutomations();
  const {
    session,
    sessionLoading,
    sessionStarting,
    sessionRestarting,
    sessionAnswering,
    sessionAsking,
    sessionError,
  } = workspace;
  const [selected, setSelected] = useState<AutomationSelection | null>(null);
  const models = automations.models;
  const signIns = automations.signIns;
  const canStart = !isVerificationActive(session);
  const activeRound = currentRound(session);
  const selection = selected ?? session?.model ?? preferred ?? defaultSelection(models, signIns);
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

  const start = () => {
    if (!selection) return;
    void workspace.startVerification(repo, number, selection);
  };

  return (
    <section className={`${card} space-y-4`} aria-label="Issue verification">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-semibold">
            <SearchCheck className="h-4 w-4" />
            Review issue
          </h2>
          <p className="mt-1 text-xs text-muted">
            Analysis only: no GitHub edit, pull request, or implementation starts.
          </p>
        </div>
        {session && (
          <span
            className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${stateClass(session.state)}`}
          >
            {STATE_LABELS[session.state] ?? session.state}
          </span>
        )}
      </div>

      {sessionLoading && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <LoaderCircle className="h-4 w-4 animate-spin" />
          Loading saved verification…
        </p>
      )}

      {sessionError && (
        <p role="alert" className="text-sm text-error">
          {sessionError}
        </p>
      )}

      {canStart && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="space-y-1 text-xs text-muted">
            Provider
            <select
              aria-label="Review Provider"
              className={select}
              value={selection?.provider ?? ""}
              onChange={(event) => {
                const provider = event.target
                  .value as AutomationSelection["provider"];
                const patch = switchAutomationProvider(provider, models);
                setSelected({
                  provider,
                  model: patch.model ?? "",
                  sign_in_id: null,
                  options: patch.options ?? {},
                });
              }}
            >
              {AUTOMATION_PROVIDERS.map((provider) => (
                <option key={provider} value={provider}>
                  {PROVIDER_LABELS[provider]}
                </option>
              ))}
            </select>
          </label>
          <div className="space-y-1 text-xs text-muted">
            <SignInSelect
              id="review-sign-in"
              label="Sign-in"
              providerTitle={selection ? (PROVIDER_LABELS[selection.provider] ?? selection.provider) : "Provider"}
              entries={selection ? signInOptions : null}
              pendingLabel={selection ? "Checking Sign-ins…" : "Select a Provider first"}
              value={choiceOf(selection?.sign_in_id)}
              disabled={!selection}
              onChange={(choice) => selection && setSelected({ ...selection, sign_in_id: signInIdOf(choice) })}
            />
          </div>
          <label className="space-y-1 text-xs text-muted">
            Model
            <select
              aria-label="Review model"
              className={select}
              value={selection?.model ?? ""}
              onChange={(event) =>
                selection &&
                setSelected({
                  ...selection,
                  ...switchAutomationModel(
                    selection.provider,
                    event.target.value,
                    models,
                  ),
                })
              }
            >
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
              aria-label="Review reasoning"
              className={select}
              value={reasoningValue}
              disabled={!choice}
              onChange={(event) =>
                selection &&
                choice &&
                setSelected({
                  ...selection,
                  options: setAutomationReasoningOption(
                    selection,
                    choice,
                    event.target.value,
                  ),
                })
              }
            >
              {(choice?.options ?? []).map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      {canStart && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className={button}
            disabled={!selection || sessionStarting || number < 1 || !repo}
            onClick={start}
          >
            {sessionStarting ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <SearchCheck className="h-4 w-4" />
            )}
            {sessionStarting
              ? "Starting…"
              : session
                ? "Verify again"
                : "Review issue"}
          </button>
          {session && canRestartVerification(session) && (
            <button
              type="button"
              className={button}
              disabled={sessionRestarting}
              onClick={() => void workspace.restartVerification(session.id)}
            >
              <RefreshCw
                className={`h-4 w-4 ${sessionRestarting ? "animate-spin" : ""}`}
              />
              {sessionRestarting ? "Restarting…" : "Restart verification"}
            </button>
          )}
          {!selection && (
            <span className="text-xs text-muted">
              A Provider with a saved Sign-in is required.
            </span>
          )}
        </div>
      )}

      {session && (
        <>
          <div className="grid gap-2 text-xs text-muted sm:grid-cols-2">
            <span>
              Issue version{" "}
              <code className="font-mono">
                {session.issue_version.fingerprint.slice(0, 12)}
              </code>{" "}
              · GitHub updated {timestamp(session.issue_version.updated_at)}
            </span>
            <span>
              {session.baseline ? (
                <>
                  Main commit{" "}
                  <code className="break-all font-mono">
                    {session.baseline.commit}
                  </code>{" "}
                  · verified {timestamp(session.baseline.verified_at)}
                </>
              ) : (
                "Main commit not resolved yet"
              )}
            </span>
            <span>
              Model: {PROVIDER_LABELS[session.model.provider]} ·{" "}
              {session.model.model}
            </span>
            {session.verified_at && (
              <span>Review completed {timestamp(session.verified_at)}</span>
            )}
          </div>

          {session.error && (
            <div
              role="alert"
              className="space-y-1 rounded-xl border border-error/40 bg-error/5 p-3 text-sm text-error"
            >
              <p className="flex items-center gap-2 font-semibold">
                <CircleAlert className="h-4 w-4" />
                {errorHeading(session)}
              </p>
              <p>{session.error}</p>
            </div>
          )}

          <VerificationRecoveryNotice session={session} />

          {session.findings && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold">Recommendation</span>
                <span
                  className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
                    session.findings.recommendation === "valid"
                      ? "border-success/30 bg-success/10 text-success"
                      : "border-warning/30 bg-warning/10 text-warning"
                  }`}
                >
                  {session.findings.recommendation}
                </span>
              </div>
              <p className="text-sm leading-6">{session.findings.summary}</p>
              <EvidenceList evidence={session.findings.evidence} />
            </div>
          )}

          <IssueImplementationPanel session={session} />

          {activeRound && (
            <VerificationRoundAnswers
              key={activeRound.index}
              session={session}
              submitting={sessionAnswering}
              onSubmit={(round, answers) => {
                void workspace.answerRound(session.id, round, answers);
              }}
            />
          )}

          <VerificationRoundHistory rounds={session.rounds} />

          {session.operator_questions.length > 0 && (
            <section aria-label="Operator questions" className="space-y-2">
              <h3 className="text-sm font-semibold">Operator questions</h3>
              <ul className="space-y-2 text-sm">
                {session.operator_questions.map((question) => (
                  <li
                    key={question.id}
                    className="rounded-xl border border-hairline bg-canvas p-3"
                  >
                    <p className="font-medium">{question.text}</p>
                    {question.reply ? (
                      <p className="mt-1 text-muted">
                        Agent reply: {question.reply}
                      </p>
                    ) : (
                      <p className="mt-1 text-xs text-warning">
                        Waiting for the agent…
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {session.state === "ready" && (
            <OperatorQuestionForm
              asking={sessionAsking}
              onAsk={(text) => workspace.askQuestion(session.id, text)}
            />
          )}
        </>
      )}
    </section>
  );
}
