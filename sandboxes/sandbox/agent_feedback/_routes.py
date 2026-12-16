"""Agent Feedback HTTP routes: sandbox or operator submissions, and the operator's inbox (contract sections 2 and 3)."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sandbox._auth import sandbox_scope

from ._models import (
    FEEDBACK_ACTION,
    OPERATOR_CREDENTIAL_ID,
    AgentFeedbackConflictError,
    AgentFeedbackError,
    AgentFeedbackNotFoundError,
    FeedbackBatch,
    FeedbackDeleteResult,
    FeedbackReportPage,
    FeedbackReportView,
    FeedbackSubmissionResult,
    FeedbackTriageRequest,
)
from ._store import default_agent_feedback_store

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


def _operator_only(request: Request) -> None:
    if sandbox_scope(request) is not None:
        raise _forbidden("Dashboard authentication required")


def _http_error(exc: AgentFeedbackError) -> HTTPException:
    if isinstance(exc, AgentFeedbackNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, AgentFeedbackConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@router.post("/api/agent-feedback/submissions", response_model=FeedbackSubmissionResult)
def submit_reports(
    batch: FeedbackBatch,
    actor: SubmissionActor = Depends(_submission_actor),
) -> FeedbackSubmissionResult:
    """Accept a batch of Agent Feedback Reports: every report persists, or none does."""
    try:
        receipts = default_agent_feedback_store().submit_batch(
            batch.reports, credential_id=actor.credential_id, known_secrets=actor.known_secrets
        )
    except AgentFeedbackError as exc:
        raise _http_error(exc) from None
    return FeedbackSubmissionResult(accepted=receipts)


@router.get("/api/agent-feedback/reports", response_model=FeedbackReportPage)
def list_reports(request: Request, page: int = Query(1, ge=1)) -> FeedbackReportPage:
    _operator_only(request)
    return default_agent_feedback_store().list_page(page)


@router.post("/api/agent-feedback/reports/{report_id}/triage", response_model=FeedbackReportView)
def triage_report(report_id: str, payload: FeedbackTriageRequest, request: Request) -> FeedbackReportView:
    _operator_only(request)
    try:
        return default_agent_feedback_store().triage(
            report_id, status=payload.status, resolution_note=payload.resolution_note
        )
    except AgentFeedbackError as exc:
        raise _http_error(exc) from None


@router.delete("/api/agent-feedback/reports/{report_id}", response_model=FeedbackDeleteResult)
def delete_report(report_id: str, request: Request) -> FeedbackDeleteResult:
    _operator_only(request)
    try:
        default_agent_feedback_store().delete(report_id)
    except AgentFeedbackError as exc:
        raise _http_error(exc) from None
    return FeedbackDeleteResult(id=report_id, deleted=True)
