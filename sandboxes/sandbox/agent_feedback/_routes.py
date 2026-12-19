"""Agent Feedback HTTP route: sandboxes and operators submit reports that become GitHub issues."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sandbox._auth import sandbox_scope

from ._github import (
    AgentFeedbackFiler,
    AgentFeedbackFilingError,
    get_agent_feedback_filer,
)
from ._models import (
    FEEDBACK_ACTION,
    OPERATOR_CREDENTIAL_ID,
    AgentFeedbackValidationError,
    FeedbackBatch,
    FeedbackSubmissionResult,
)

router = APIRouter(tags=["agent-feedback"])


@dataclass(frozen=True)
class SubmissionActor:
    """Who submits a batch, and the bearer secrets a report must not quote."""

    credential_id: str
    known_secrets: tuple[str, ...] = ()


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _bearer_secrets(request: Request) -> tuple[str, ...]:
    """The presented sandbox token and its secret half, so a report that quotes either is refused."""
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.startswith("Bearer ") else ""
    _, _, secret = token.partition(".")
    return tuple(value for value in (token, secret) if value)


def _submission_actor(request: Request) -> SubmissionActor:
    """Resolve the submitter before the body is validated, so a credential without the action always gets 403."""
    scope = sandbox_scope(request)
    if scope is None:
        if getattr(request.state, "host_grant", False):
            raise _forbidden("Agent feedback is submitted with a sandbox credential or the Dashboard login.")
        return SubmissionActor(credential_id=OPERATOR_CREDENTIAL_ID)
    if not scope.allows(FEEDBACK_ACTION):
        raise _forbidden("This sandbox credential cannot submit agent feedback.")
    return SubmissionActor(credential_id=scope.credential_id, known_secrets=_bearer_secrets(request))


def _filer() -> AgentFeedbackFiler:
    return get_agent_feedback_filer()


@router.post("/api/agent-feedback/submissions", response_model=FeedbackSubmissionResult)
def submit_reports(
    batch: FeedbackBatch,
    actor: SubmissionActor = Depends(_submission_actor),
) -> FeedbackSubmissionResult:
    """Validate and screen the batch, then create one GitHub issue per report."""
    if not batch.reports:
        return FeedbackSubmissionResult(accepted=[])
    try:
        filer = _filer()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
    try:
        accepted = filer.submit_batch(
            batch.reports, credential_id=actor.credential_id, known_secrets=actor.known_secrets
        )
    except AgentFeedbackValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    except AgentFeedbackFilingError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": str(exc),
                "accepted": [item.model_dump() for item in exc.created],
            },
        ) from None
    return FeedbackSubmissionResult(accepted=accepted)
