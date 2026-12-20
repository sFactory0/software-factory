"""Issue workspace contracts for direct Issue reads and verification sessions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, computed_field, model_validator

from sandbox.automations._models import ModelSelection
from sandbox.automations._survival import ExecutionRecoveryFields

VerificationState = Literal[
    "queued",
    "preparing",
    "verifying",
    "awaiting_answers",
    "ready",
    "implementing",
    "checking",
    "publishing",
    "completed",
    "partial",
    "needs_decision",
    "quota_blocked",
    "failed",
    "cancelled",
]
FailureStage = Literal["preparation", "execution"]
Recommendation = Literal["valid", "close", "update"]
RoundState = Literal["pending", "awaiting", "submitted"]
AnswerMode = Literal["yes", "custom"]
ActionName = Literal["close", "update"]
ActionState = Literal[
    "intent",
    "comment_posted",
    "closed",
    "update_applied",
    "failed",
    "needs_verification",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class IssueDependency(BaseModel):
    """One GitHub Issue relationship shown as context on the issue page."""

    repo: str
    number: int
    title: str
    url: str
    state: str


class IssueDetail(BaseModel):
    """A single Issue read independently of Inbox eligibility or the retained graph."""

    repo: str
    number: int
    title: str
    body: str
    state: str
    labels: list[str] = Field(default_factory=list)
    url: str
    updated_at: str
    fingerprint: str
    blocked_by: list[IssueDependency] = Field(default_factory=list)
    blocking: list[IssueDependency] = Field(default_factory=list)
    dependencies_known: bool = True
    dependency_error: str | None = None
    fetched_at: str


class IssueWorkspaceError(Exception):
    """Base class for issue workspace failures translated by the HTTP adapter."""


class IssueNotFound(IssueWorkspaceError):
    """The Issue does not exist, is a pull request, or is not readable."""


class IssueAccessDenied(IssueWorkspaceError):
    """The repository or Issue is outside the operator's access boundary."""


class IssueUnavailable(IssueWorkspaceError):
    """GitHub could not complete the read."""


class InvalidModel(IssueWorkspaceError):
    """The selected Provider/model/Sign-in is not available for automation."""


class SessionNotFound(IssueWorkspaceError):
    """No Issue Verification Session has this identity."""


class SessionConflict(ValueError):
    """The session changed while a caller held an older view of it."""


class InvalidAction(ValueError):
    """A reviewed action request is incomplete, contradictory, or a no-op."""


class ReceiptNotFound(IssueWorkspaceError):
    """No durable action receipt has this identity."""


class ImplementationBlocked(IssueWorkspaceError):
    """A reviewed implementation precondition no longer holds; no run was dispatched."""


class PreparationError(IssueWorkspaceError):
    """The latest-main checkout or its dependency bootstrap failed."""


class IssueVersion(BaseModel):
    """The exact Issue content a verification session assessed."""

    title: str
    body: str
    labels: list[str] = Field(default_factory=list)
    fingerprint: str
    updated_at: str


class VerificationBaseline(BaseModel):
    """The latest remote main commit checked out for one verification session."""

    ref: str = "refs/heads/main"
    commit: str
    verified_at: str


class VerificationEvidence(BaseModel):
    """One file or code reference supporting the recommendation."""

    file: str
    lines: str | None = None
    code: str | None = None
    note: str | None = None


class VerificationAnswer(BaseModel):
    """The operator's answer to one agent question: Yes or nonempty custom text."""

    mode: AnswerMode
    text: str = Field(min_length=1)


class VerificationQuestion(BaseModel):
    """One durable question identified by its round and stable question id."""

    id: str
    round: int = 1
    text: str
    recommended_answer: str
    state: Literal["pending", "answered"] = "pending"
    answer: VerificationAnswer | None = None


class VerificationResult(BaseModel):
    """The model's findings for the recorded Issue version and main commit."""

    recommendation: Recommendation
    summary: str
    evidence: list[VerificationEvidence] = Field(min_length=1)
    proposed_title: str | None = None
    proposed_body: str | None = None
    close_comment: str | None = None
    questions: list[VerificationQuestion] = Field(default_factory=list)


class VerificationRound(BaseModel):
    """One set of agent questions plus the operator answers for that set.

    A round is never replaced: each continued assessment appends the next index so
    the prior recommendations, answers, findings, and evidence remain visible.
    """

    index: int = Field(ge=1)
    state: RoundState = "pending"
    questions: list[VerificationQuestion] = Field(default_factory=list)
    findings: VerificationResult | None = None
    created_at: str = Field(default_factory=now_iso)
    submitted_at: str | None = None


class OperatorQuestion(BaseModel):
    """An operator-originated question or challenge with the agent's reply."""

    id: str
    text: str
    state: Literal["queued", "answered"] = "queued"
    reply: str | None = None
    asked_at: str = Field(default_factory=now_iso)
    answered_at: str | None = None


class ReviewedActions(BaseModel):
    """The exact Close/Update payload the operator reviews for a ready session."""

    close_comment: str | None = None
    update_title: str | None = None
    update_body: str | None = None
    stale: bool = False
    stale_reason: str | None = None


class ActionReceipt(BaseModel):
    """Durable idempotency record for one reviewed action and reviewed version."""

    id: str
    session_id: str
    action: ActionName
    reviewed_version: str
    state: ActionState = "intent"
    payload: dict[str, str] = Field(default_factory=dict)
    marker: str | None = None
    detail: str | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)


class ActionOutcome(BaseModel):
    """The confirmed or partial result of applying one reviewed action."""

    action: ActionName
    receipt: ActionReceipt
    applied: bool = False
    partial: bool = False
    message: str = ""


class VerificationSession(ExecutionRecoveryFields):
    """Durable Issue Verification Session state, independent of Automation Runs."""

    id: str
    repo: str
    number: int
    state: VerificationState = "queued"
    issue_version: IssueVersion
    baseline: VerificationBaseline | None = None
    model: ModelSelection
    findings: VerificationResult | None = None
    # The explicit issue-page implementation run, once the operator authorizes it.
    run_id: str | None = None
    # The legacy flat list of the current round. It is kept in sync with ``rounds``
    # so sessions written before rounds existed still load and serialize as round 1.
    questions: list[VerificationQuestion] = Field(default_factory=list)
    rounds: list[VerificationRound] = Field(default_factory=list)
    operator_questions: list[OperatorQuestion] = Field(default_factory=list)
    stale: bool = False
    stale_reason: str | None = None
    action_receipts: list[ActionReceipt] = Field(default_factory=list)
    image_digest: str | None = None
    error: str | None = None
    failure_stage: FailureStage | None = None
    # Session runtime identity, persisted so a restart can reconnect instead of
    # cloning into an already-populated workspace or dispatching a second thread.
    thread_id: str | None = None
    container_id: str | None = None
    workspace_path: str | None = None
    project_id: str | None = None
    continue_pending: bool = False
    pending_round: int | None = None
    pending_question_id: str | None = None
    restart_pending: bool = False
    restarted_at: str | None = None
    previous_session_id: str | None = None
    history_lost: bool = False
    remaining_seconds: int | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)
    claimed_at: str | None = None
    verified_at: str | None = None
    finished_at: str | None = None
    deadline_at: str | None = None

    @model_validator(mode="after")
    def _migrate_and_sync_questions(self):
        if self.rounds:
            self.questions = list(self.rounds[-1].questions)
            return self
        if not self.questions:
            return self
        state: RoundState = "pending"
        if any(question.state == "answered" for question in self.questions):
            state = "submitted"
        elif self.state == "awaiting_answers":
            state = "awaiting"
        self.rounds = [
            VerificationRound(
                index=1,
                state=state,
                questions=[
                    question.model_copy(update={"round": 1})
                    for question in self.questions
                ],
                findings=self.findings,
                created_at=self.created_at,
                submitted_at=self.updated_at if state == "submitted" else None,
            )
        ]
        self.questions = list(self.rounds[0].questions)
        return self

    @computed_field
    @property
    def reviewed_actions(self) -> ReviewedActions:
        """The exact action payloads displayed for review, independent of receipts."""
        findings = self.findings
        return ReviewedActions(
            close_comment=findings.close_comment if findings else None,
            update_title=findings.proposed_title if findings else None,
            update_body=findings.proposed_body if findings else None,
            stale=self.stale,
            stale_reason=self.stale_reason,
        )


class SessionProgress(BaseModel):
    """Session plus linked execution/publication placeholders that S6/S7 extend."""

    session: VerificationSession
    run: dict | None = None
    publication: dict | None = None
