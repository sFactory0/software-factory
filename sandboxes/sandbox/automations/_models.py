"""Automation task and run contracts (public views never include private snapshots)."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

Provider = Literal["codex", "claude", "antigravity"]
RunStatus = Literal[
    "queued",
    "preparing",
    "running",
    "checking",
    "publishing",
    "awaiting_input",
    "cancel_requested",
    "completed",
    "no_change",
    "needs_decision",
    "quota_blocked",
    "failed",
    "timed_out",
    "cancelled",
    "interrupted",
    "missed",
    "skipped",
    "needs_verification",
]
TERMINAL = {
    "completed",
    "no_change",
    "needs_decision",
    "quota_blocked",
    "failed",
    "timed_out",
    "cancelled",
    "interrupted",
    "missed",
    "skipped",
    "needs_verification",
}


def resolve_catalog_repository(
    catalog: Any,
    raw: str,
    *,
    allowed_org: str | None = None,
    org_error: str = "Repository must belong to the configured GitHub organization",
    missing_error: str = "Select a repository from the Repository Catalog; refresh it if necessary",
) -> tuple[str, str]:
    """Validate and resolve a target repository against the persisted Repository Catalog."""
    from sandbox.apps._github_repos import EXCLUDED_INFRA_REPOS, normalize_repo_spec

    org = allowed_org or getattr(catalog, "org", None)
    full, owner, name = normalize_repo_spec(raw, default_org=org)
    if org and owner.casefold() != org.casefold():
        raise ValueError(org_error)
    if name.casefold() in EXCLUDED_INFRA_REPOS:
        raise ValueError("This repository is not available for automation")
    repos = getattr(catalog, "repos", [])
    match = next((r for r in repos if r.full_name.casefold() == full.casefold()), None)
    if match is None:
        raise ValueError(missing_error)
    return match.full_name, match.default_branch


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_schedule_time(value: str) -> str:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("schedule_time must use strict HH:MM format")
    return value


class ToolRequirement(BaseModel):
    name: str
    command: list[str] = Field(min_length=1)
    expected: str | None = None


class ModelSelection(BaseModel):
    provider: Provider
    sign_in_id: str
    model: str
    options: dict[str, Any] = Field(default_factory=dict)


class Readiness(BaseModel):
    ready: bool = False
    detail: str = "Not checked"
    checks: list[dict[str, Any]] = Field(default_factory=list)


class Task(BaseModel):
    id: str
    revision: int = 1
    name: str
    repo: str
    branch: str | None = None
    skill: str = ""
    prompt: str = ""
    files: dict[str, str] = Field(default_factory=dict)
    dockerfile: str = ""
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    image_digest: str | None = None
    readiness: Readiness = Field(default_factory=Readiness)
    schedule_time: str = "09:00"
    timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"
    grace_minutes: int = Field(default=30, ge=0, le=1440)
    deadline_minutes: int = Field(default=90, ge=1, le=1440)
    models: list[ModelSelection] = Field(default_factory=list)
    issue_labels: list[str] = Field(default_factory=list)
    enabled: bool = False
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        return _validate_schedule_time(value)


class TaskCreate(BaseModel):
    name: str
    repo: str
    branch: str | None = None
    skill: str = ""
    prompt: str = ""
    files: dict[str, str] = Field(default_factory=dict)
    dockerfile: str = ""
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    schedule_time: str = "09:00"
    grace_minutes: int = 30
    deadline_minutes: int = 90
    models: list[ModelSelection] = Field(default_factory=list)
    issue_labels: list[str] = Field(default_factory=list)

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        return _validate_schedule_time(value)


class TaskUpdate(TaskCreate):
    expected_revision: int


class Blocker(BaseModel):
    number: int
    title: str
    url: str
    state: str
    repo: str | None = None


class DependencyNode(BaseModel):
    key: str
    repo: str
    number: int
    title: str
    url: str
    state: str = "unknown"
    ready: bool = False
    blocked: bool = False
    context: bool = False
    in_cycle: bool = False


class DependencyEdge(BaseModel):
    blocker: str
    dependent: str
    in_cycle: bool = False


class IssueDependencyGraph(BaseModel):
    repo: str
    nodes: list[DependencyNode] = Field(default_factory=list)
    edges: list[DependencyEdge] = Field(default_factory=list)
    cycles: list[list[str]] = Field(default_factory=list)
    mermaid: str = ""
    open_issues: int = 0
    refreshed_at: str = Field(default_factory=now_iso)


class IssueSnapshot(BaseModel):
    repo: str
    number: int
    title: str
    body: str
    url: str
    updated_at: str
    fingerprint: str
    labels: list[str] = Field(default_factory=list)
    blocked_by: list[Blocker] = Field(default_factory=list)
    blocked_reason: str | None = None
    status: str = "ready"
    run_id: str | None = None
    pr_url: str | None = None


class Run(BaseModel):
    id: str
    task_id: str
    task_revision: int
    source: Literal["scheduled", "manual", "resume"]
    status: RunStatus = "queued"
    issue: IssueSnapshot | None = None
    pending_inputs: list[dict[str, Any]] = Field(default_factory=list)
    input_answers: list[dict[str, Any]] = Field(default_factory=list)
    awaiting_input_since: str | None = None
    remaining_seconds: float | None = None
    continue_pending: bool = False
    scheduled_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    deadline_at: str | None = None
    container_id: str | None = None
    workspace_path: str | None = None
    branch: str | None = None
    base_commit: str | None = None
    thread_id: str | None = None
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    summary: str | None = None
    error: str | None = None
    pr_url: str | None = None
    resume_of: str | None = None
    # Normalized T3 shell projection for the run canvas. Kept out of list responses.
    orchestration: dict[str, Any] | None = None
