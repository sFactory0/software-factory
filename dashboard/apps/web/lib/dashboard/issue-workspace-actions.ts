import type {
  ActionReceipt,
  ActionReceiptState,
  IssueDetail,
  ReviewedActionOutcome,
  UpdatePreview,
  VerificationSession,
} from "./issue-workspace-types";

export const ACTION_STATE_LABELS: Record<ActionReceiptState, string> = {
  intent: "Action pending",
  comment_posted: "Closing comment posted; close pending",
  closed: "Closed on GitHub",
  update_applied: "Update applied",
  failed: "GitHub action failed",
  needs_verification: "Needs refreshed verification",
};

/** The reviewed closing explanation, falling back to the raw finding. */
export function reviewedCloseComment(session: VerificationSession | null) {
  if (!session) return "";
  return (
    session.reviewed_actions?.close_comment ??
    session.findings?.close_comment ??
    ""
  );
}

/** The exact reviewed title/body payload, including the pre-review fallback. */
export function reviewedUpdate(session: VerificationSession | null) {
  return {
    title:
      session?.reviewed_actions?.update_title ??
      session?.findings?.proposed_title ??
      null,
    body:
      session?.reviewed_actions?.update_body ??
      session?.findings?.proposed_body ??
      null,
  };
}

/** The title/body diff the operator reviews before confirming an Update. */
export function updatePreview(
  session: VerificationSession | null,
  issue: IssueDetail | null,
): UpdatePreview[] {
  const { title, body } = reviewedUpdate(session);
  const preview: UpdatePreview[] = [];
  if (title !== null) {
    preview.push({
      field: "title",
      before: issue?.title ?? "",
      after: title,
      changed: title !== (issue?.title ?? ""),
    });
  }
  if (body !== null) {
    preview.push({
      field: "body",
      before: issue?.body ?? "",
      after: body,
      changed: body !== (issue?.body ?? ""),
    });
  }
  return preview;
}

export function hasUpdateChange(
  session: VerificationSession | null,
  issue: IssueDetail | null,
) {
  return updatePreview(session, issue).some((item) => item.changed);
}

export function isSessionStale(session: VerificationSession | null) {
  return Boolean(
    session && (session.stale === true || session.reviewed_actions?.stale),
  );
}

export function staleReason(session: VerificationSession | null) {
  return (
    session?.stale_reason ??
    session?.reviewed_actions?.stale_reason ??
    "This verification session is stale. Start a new verification session and review refreshed findings."
  );
}

/** Both reviewed actions require completed clarification with no open round. */
export function canApplyReviewedActions(session: VerificationSession | null) {
  return Boolean(
    session &&
      session.state === "ready" &&
      session.findings &&
      !isSessionStale(session) &&
      !session.rounds.some((round) => round.state === "awaiting"),
  );
}

export function actionReceipts(session: VerificationSession | null) {
  return session?.action_receipts ?? [];
}

export function latestActionReceipt(
  session: VerificationSession | null,
  lastAction: ReviewedActionOutcome | null,
) {
  if (lastAction) return lastAction.receipt;
  const receipts = actionReceipts(session);
  return receipts[receipts.length - 1] ?? null;
}

export function receiptTone(receipt: ActionReceipt | null) {
  if (!receipt) return "muted" as const;
  if (receipt.state === "closed" || receipt.state === "update_applied") {
    return "success" as const;
  }
  if (receipt.state === "failed" || receipt.state === "needs_verification") {
    return "error" as const;
  }
  return "warning" as const;
}

export function receiptLabel(receipt: ActionReceipt | null) {
  return receipt ? ACTION_STATE_LABELS[receipt.state] : "";
}
