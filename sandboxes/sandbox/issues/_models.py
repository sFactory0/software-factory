"""Issue Draft records and validated editor/refinement contracts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IssueKind = Literal["auto", "bug", "feature"]


class DraftFields(BaseModel):
    """Only operator-editable fields; publication state cannot be supplied by callers."""

    model_config = ConfigDict(extra="forbid")
    repo: str = Field(min_length=3, max_length=150)
    kind: IssueKind = "auto"
    raw_text: str = Field(default="", max_length=32000)
    title: str = Field(default="", max_length=256)
    body: str = Field(default="", max_length=50000)
    answers: str = Field(default="", max_length=16000)
    acknowledge_unknowns: bool = False


class OpenIssue(BaseModel):
    """One open, published GitHub issue offered for selection in the Scratchpad (ADR 0123)."""

    number: int = Field(ge=1)
    title: str
    url: str
    labels: list[str] = Field(default_factory=list)
    updated_at: str


class OpenIssuePage(BaseModel):
    """A page of open issues; ``next_cursor`` continues the list and is None on the last page."""

    repo: str
    issues: list[OpenIssue]
    next_cursor: str | None = None
    # Set only by the saved-snapshot routes; the live route leaves them at their defaults.
    available: bool = True
    refreshed_at: str | None = None
    error: str | None = None


class IssueImprovement(BaseModel):
    """Structured output from the primary Scratchpad model."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["bug", "feature"]
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1, max_length=50000)
    questions: list[str] = Field(default_factory=list, max_length=20)


class IssueDraft(DraftFields):
    """One durable aggregate, including its publication intent and receipt."""

    id: str
    version: int = 1
    status: Literal["draft", "publishing", "unknown", "published", "discarded"] = "draft"
    improved: bool = False
    questions: list[str] = Field(default_factory=list)
    model: str = ""
    template: str = ""
    updated_at: str
    attempt_id: str | None = None
    issue_url: str | None = None
    issue_number: int | None = None
    error: str | None = None


class DraftConflict(ValueError):
    """The caller's revision is stale or the draft is reserved for publication."""


def publication_body(draft: IssueDraft) -> str:
    """The recovery marker is stable across definitive-failure retries."""
    body = draft.body.rstrip()
    if draft.acknowledge_unknowns and draft.questions:
        body += "\n\n## Unresolved information\n" + "\n".join(
            f"- Unknown / not confirmed: {question}" for question in draft.questions
        )
    return body + f"\n\n<!-- software-factory-issue-draft:{draft.id} -->"
