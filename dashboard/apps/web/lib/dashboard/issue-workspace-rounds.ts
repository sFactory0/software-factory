import type {
  AnswerDraft,
  VerificationRound,
  VerificationSession,
} from "./issue-workspace-types";

const ACTIVE_POLL_STATES = [
  "queued",
  "preparing",
  "verifying",
  "implementing",
  "checking",
  "publishing",
] as const;
const BLOCKING_STATES = [
  "queued",
  "preparing",
  "verifying",
  "awaiting_answers",
  "implementing",
  "checking",
  "publishing",
] as const;

export const POLL_MS = 2500;

export function isVerificationPolling(session: VerificationSession | null) {
  return Boolean(
    session &&
      ACTIVE_POLL_STATES.includes(
        session.state as (typeof ACTIVE_POLL_STATES)[number],
      ),
  );
}

/** A session that owns verification work; starting another would duplicate it. */
export function isVerificationActive(session: VerificationSession | null) {
  return Boolean(
    session &&
      BLOCKING_STATES.includes(session.state as (typeof BLOCKING_STATES)[number]),
  );
}

/** Ready, failed, paused, or cancelled findings are history: Verify again is safe. */
export function isVerificationTerminal(session: VerificationSession | null) {
  return Boolean(session && !isVerificationActive(session));
}

export function currentRound(
  session: VerificationSession | null,
): VerificationRound | null {
  if (!session) return null;
  return (
    session.rounds.find((round) => round.state === "awaiting") ??
    session.rounds[session.rounds.length - 1] ??
    null
  );
}

export function isAwaitingAnswers(session: VerificationSession | null) {
  return Boolean(
    session &&
      session.state === "awaiting_answers" &&
      currentRound(session)?.state === "awaiting",
  );
}

/** Submit is enabled only when every pending question has a Yes or nonempty custom answer. */
export function roundAnswersComplete(
  round: VerificationRound | null,
  drafts: Record<string, AnswerDraft>,
) {
  if (!round || !round.questions.length) return false;
  return round.questions.every((question) => {
    if (question.state === "answered") return true;
    const draft = drafts[question.id];
    return Boolean(
      draft &&
        (draft.mode === "yes" ||
          (draft.mode === "custom" && draft.custom.trim().length > 0)),
    );
  });
}
