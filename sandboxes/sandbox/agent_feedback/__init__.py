"""Agent Feedback API: files submitted reports as GitHub issues through the Factory GitHub connection."""

from __future__ import annotations

from ._github import (
    AgentFeedbackFiler,
    AgentFeedbackFilingError,
    compose_issue_body,
    get_agent_feedback_filer,
)
from ._models import (
    FEEDBACK_ACTION,
    MAX_BATCH_SIZE,
    AgentFeedbackError,
    AgentFeedbackValidationError,
    FeedbackBatch,
    FeedbackIssue,
    FeedbackProvenance,
    FeedbackReport,
    FeedbackSubmissionResult,
)
from ._routes import router as agent_feedback_router

__all__ = [
    "FEEDBACK_ACTION",
    "MAX_BATCH_SIZE",
    "AgentFeedbackError",
    "AgentFeedbackFiler",
    "AgentFeedbackFilingError",
    "AgentFeedbackValidationError",
    "FeedbackBatch",
    "FeedbackIssue",
    "FeedbackProvenance",
    "FeedbackReport",
    "FeedbackSubmissionResult",
    "agent_feedback_router",
    "compose_issue_body",
    "get_agent_feedback_filer",
]
