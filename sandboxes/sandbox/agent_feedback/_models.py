"""Agent Feedback Report schema: strict request models, receipts, report views and error types (contract v1)."""

import re
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_serializer,
    field_validator,
)

PAGE_SIZE = 3
MAX_BATCH_SIZE = 20
REPORT_ID_PREFIX = "afr-"
FEEDBACK_ACTION = "agent-feedback"
OPERATOR_CREDENTIAL_ID = "operator"
PULL_REQUEST_URL_LIMIT = 300

ReportType = Literal["problem_report", "improvement_proposal"]
ReportCategory = Literal[
    "tooling", "environment", "agent_context", "test_performance", "artifact_size", "architecture", "other"
]
ReportStatus = Literal["open", "resolved", "dismissed"]
TriageStatus = Literal["resolved", "dismissed"]

_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{7,127}")
_OWNER_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_HEX_REVISION = re.compile(r"[0-9A-Fa-f]{7,64}")

# Free text is stripped first, so the length limits apply to the words a reader sees.
Title160 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Summary500 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Branch200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
SandboxId120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text2000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Text4000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AgentFeedbackError(Exception):
    """Base error for agent feedback submission, triage and deletion."""


class AgentFeedbackValidationError(AgentFeedbackError):
    """A report or note breaks a rule the schema cannot express, such as the secret screen (HTTP 422)."""


class AgentFeedbackNotFoundError(AgentFeedbackError):
    """The report id is unknown (HTTP 404)."""


class AgentFeedbackConflictError(AgentFeedbackError):
    """An idempotency key was reused with other content, or the report is no longer open (HTTP 409)."""


class _Strict(BaseModel):
    """Unknown fields are a validation error, so a misspelled field never drops content silently."""

    model_config = ConfigDict(extra="forbid")


class FeedbackProvenance(_Strict):
    """Where the observation arose. Every key is required; a null means the agent did not know the value."""

    implementation_summary: Summary500
    target_repository: str | None
    branch: Branch200 | None
    source_revision: str | None
    uncommitted_changes: StrictBool | None
    pull_request_url: str | None
    merge_commit: str | None
    sandbox_id: SandboxId120 | None

    @field_validator("target_repository")
    @classmethod
    def _owner_and_name(cls, value: str | None) -> str | None:
        if value is not None and _OWNER_NAME.fullmatch(value) is None:
            raise ValueError("target_repository must be owner/name")
        return value

    @field_validator("source_revision", "merge_commit")
    @classmethod
    def _revision(cls, value: str | None) -> str | None:
        if value is not None and _HEX_REVISION.fullmatch(value) is None:
            raise ValueError("a revision must be 7 to 64 hexadecimal characters")
        return value

    @field_validator("pull_request_url")
    @classmethod
    def _https_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            len(value) > PULL_REQUEST_URL_LIMIT
            or parts.scheme != "https"
            or not parts.netloc
            or any(character.isspace() for character in value)
        ):
            raise ValueError(f"pull_request_url must be an https URL of at most {PULL_REQUEST_URL_LIMIT} characters")
        return value


class FeedbackReport(_Strict):
    """One Agent Feedback Report as a sandbox or operator submits it."""

    idempotency_key: str
    type: ReportType
    category: ReportCategory
    title: Title160
    observation: Text4000
    expected_behavior: Text2000 | None
    impact: Text2000
    suspected_cause: Text2000 | None
    evidence: Text4000 | None
    recommendation: Text2000 | None
    observed_at: datetime | None
    provenance: FeedbackProvenance

    @field_validator("idempotency_key")
    @classmethod
    def _well_formed_key(cls, value: str) -> str:
        if _IDEMPOTENCY_KEY.fullmatch(value) is None:
            raise ValueError(
                "idempotency_key must be 8 to 128 characters: a letter or digit, then letters, digits, '.', '_', ':' or '-'"
            )
        return value

    @field_validator("observed_at")
    @classmethod
    def _offset_required(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("observed_at must be an RFC 3339 datetime with a UTC offset")
        return value.astimezone(timezone.utc)

    @field_serializer("observed_at")
    def _serialize_observed_at(self, value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None


class FeedbackBatch(_Strict):
    """The submission body: zero to twenty reports, judged as one unit."""

    reports: list[FeedbackReport] = Field(max_length=MAX_BATCH_SIZE)


class FeedbackReceipt(BaseModel):
    """The per-report answer to a submission: created now, or replayed from an earlier identical retry."""

    idempotency_key: str
    outcome: Literal["created", "replayed"]
    report_id: str
    created_at: str
    created_at_ist: str


class FeedbackSubmissionResult(BaseModel):
    accepted: list[FeedbackReceipt]


class FeedbackReportView(BaseModel):
    """A stored report as the Agent Feedback Inbox reads it."""

    id: str
    type: ReportType
    category: ReportCategory
    title: str
    status: ReportStatus
    observation: str
    expected_behavior: str | None
    impact: str
    suspected_cause: str | None
    evidence: str | None
    recommendation: str | None
    observed_at: str | None
    provenance: FeedbackProvenance
    credential_id: str
    created_at: str
    created_at_ist: str
    triaged_at: str | None
    resolution_note: str | None


class FeedbackReportPage(BaseModel):
    page: int
    page_size: int
    total: int
    pages: int
    reports: list[FeedbackReportView]


class FeedbackTriageRequest(_Strict):
    status: TriageStatus
    resolution_note: Text2000


class FeedbackDeleteResult(BaseModel):
    id: str
    deleted: bool
