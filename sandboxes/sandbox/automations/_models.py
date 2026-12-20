"""Automation task and run contracts (public views never include private snapshots)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Literal, get_args
from pydantic import BaseModel, Field, field_validator, model_validator

from ._survival import ExecutionRecoveryFields

Provider = Literal["codex", "claude", "antigravity", "opencode"]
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
    "partial",
]


@dataclass(frozen=True)
class RunLifecycle:
    """One Automation Run status and the lifecycle facts the code derives from it.

    ``active`` runs are unsettled: they may still change without an explicit resume,
    and they hold the per-Issue duplicate guard. ``worker_slot`` narrows that to the
    runs a worker may hold or reclaim. ``resumable`` terminal runs accept an explicit
    continuation. ``session_state`` is the durable Issue Verification Session state.
    """

    status: RunStatus
    active: bool
    terminal: bool
    worker_slot: bool
    resumable: bool
    session_state: str


RUN_LIFECYCLE: tuple[RunLifecycle, ...] = (
    RunLifecycle("queued", True, False, False, False, "implementing"),
    RunLifecycle("preparing", True, False, True, False, "implementing"),
    RunLifecycle("running", True, False, True, False, "implementing"),
    RunLifecycle("checking", True, False, True, False, "checking"),
    RunLifecycle("publishing", True, False, True, False, "publishing"),
    RunLifecycle("awaiting_input", True, False, False, False, "implementing"),
    RunLifecycle("cancel_requested", True, False, True, False, "implementing"),
    RunLifecycle("completed", False, True, False, False, "completed"),
    RunLifecycle("no_change", False, True, False, False, "completed"),
    RunLifecycle("needs_decision", False, True, False, False, "needs_decision"),
    RunLifecycle("quota_blocked", False, True, False, True, "quota_blocked"),
    RunLifecycle("failed", False, True, False, True, "failed"),
    RunLifecycle("timed_out", False, True, False, True, "failed"),
    RunLifecycle("cancelled", False, True, False, False, "cancelled"),
    RunLifecycle("interrupted", False, True, False, True, "failed"),
    RunLifecycle("missed", False, True, False, False, "failed"),
    RunLifecycle("skipped", False, True, False, False, "failed"),
    RunLifecycle("needs_verification", False, True, False, True, "failed"),
    RunLifecycle("partial", False, True, False, True, "partial"),
)


def _validate_run_lifecycle(rows: tuple[RunLifecycle, ...]) -> None:
    """A status is classified exactly once, and its lifecycle flags agree."""
    declared = get_args(RunStatus)
    seen = [row.status for row in rows]
    repeated = {status for status in seen if seen.count(status) > 1}
    if repeated:
        raise ValueError(f"Run lifecycle repeats statuses: {sorted(repeated)}")
    missing = set(declared) - set(seen)
    unknown = set(seen) - set(declared)
    if missing or unknown:
        raise ValueError(
            f"Run lifecycle must classify every RunStatus exactly once; "
            f"missing={sorted(missing)} unknown={sorted(unknown)}"
        )
    for row in rows:
        if row.active == row.terminal:
            raise ValueError(
                f"Run status {row.status!r} must be either active or terminal"
            )
        if row.worker_slot and not row.active:
            raise ValueError(
                f"Run status {row.status!r} cannot own a worker slot outside the active set"
            )
        if row.resumable and not row.terminal:
            raise ValueError(
                f"Run status {row.status!r} cannot be resumable before it is terminal"
            )


_validate_run_lifecycle(RUN_LIFECYCLE)

ACTIVE_STATUS_ORDER: tuple[str, ...] = tuple(
    row.status for row in RUN_LIFECYCLE if row.active
)
ACTIVE_STATUSES = frozenset(ACTIVE_STATUS_ORDER)
TERMINAL_STATUSES = frozenset(
    row.status for row in RUN_LIFECYCLE if row.terminal
)
WORKER_SLOT_STATUSES = frozenset(row.status for row in RUN_LIFECYCLE if row.worker_slot)
RESUMABLE_STATUSES = frozenset(row.status for row in RUN_LIFECYCLE if row.resumable)
SESSION_STATE_BY_RUN_STATUS = {row.status: row.session_state for row in RUN_LIFECYCLE}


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


def issue_page_run(run) -> bool:
    """Identify explicit issue-page authorization without consulting task labels."""
    return bool(
        getattr(run, "issue_authorized", False)
        or getattr(run, "source_session_id", None)
    )


def _validate_schedule_time(value: str) -> str:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("schedule_time must use strict HH:MM format")
    return value


def issue_fingerprint(row: dict[str, Any], labels: list[str]) -> str:
    """Hash the reviewed Issue title, body, and sorted label names."""
    spec = json.dumps(
        {
            "title": row.get("title", ""),
            "body": row.get("body") or "",
            "labels": sorted(labels),
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(spec.encode()).hexdigest()


def _validate_required_checks(value: list[list[str]]) -> list[list[str]]:
    for argv in value:
        if not argv or any(
            not isinstance(part, str) or not part.strip() for part in argv
        ):
            raise ValueError(
                "Each required check must be a nonempty argv list of strings"
            )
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


class RepositorySettings(BaseModel):
    """Repository-wide execution configuration shared by Issue work and Saved tasks.

    It reuses the immutable Task revision storage the host runtime already
    snapshots, but it is not runnable or schedulable and is never listed with
    Saved tasks.
    """
    repo: str
    revision: int = 1
    branch: str | None = None
    dockerfile: str = ""
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    required_checks: list[list[str]] = Field(default_factory=list)
    deadline_minutes: int = Field(default=90, ge=1, le=1440)
    models: list[ModelSelection] = Field(default_factory=list)
    orchestrator: ModelSelection | None = None
    subagent: ModelSelection | None = None
    image_digest: str | None = None
    readiness: Readiness = Field(default_factory=Readiness)
    updated_at: str = Field(default_factory=now_iso)

    @field_validator("required_checks")
    @classmethod
    def validate_required_checks(cls, value: list[list[str]]) -> list[list[str]]:
        return _validate_required_checks(value)

    @model_validator(mode="after")
    def role_selections_together(self):
        if (self.orchestrator is None) != (self.subagent is None):
            raise ValueError("Orchestrator and Subagent models must be configured together")
        return self


class RepositorySettingsUpdate(BaseModel):
    repo: str
    branch: str | None = None
    dockerfile: str = ""
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    required_checks: list[list[str]] = Field(default_factory=list)
    deadline_minutes: int = Field(default=90, ge=1, le=1440)
    models: list[ModelSelection] = Field(default_factory=list)
    orchestrator: ModelSelection | None = None
    subagent: ModelSelection | None = None

    @field_validator("required_checks")
    @classmethod
    def validate_required_checks(cls, value: list[list[str]]) -> list[list[str]]:
        return _validate_required_checks(value)

    @model_validator(mode="after")
    def role_selections_together(self):
        if (self.orchestrator is None) != (self.subagent is None):
            raise ValueError("Orchestrator and Subagent models must be configured together")
        return self


def repository_settings_from_task(task: Task) -> RepositorySettings:
    """Project the hidden revision record onto the public repository configuration."""
    return RepositorySettings(
        repo=task.repo, revision=task.revision, branch=task.branch,
        dockerfile=task.dockerfile, required_tools=task.required_tools,
        required_checks=task.required_checks, deadline_minutes=task.deadline_minutes,
        models=task.models, orchestrator=task.orchestrator, subagent=task.subagent,
        image_digest=task.image_digest, readiness=task.readiness, updated_at=task.updated_at,
    )


def repository_settings_task(settings: RepositorySettings, *, task_id: str,
                             prompt: str = "", files: dict[str, str] | None = None) -> Task:
    """Build the immutable snapshot the existing host runtime executes."""
    return Task(
        id=task_id, revision=settings.revision,
        name=f"{settings.repo} repository settings", repo=settings.repo,
        branch=settings.branch, prompt=prompt, files=files or {},
        dockerfile=settings.dockerfile, required_tools=settings.required_tools,
        required_checks=settings.required_checks, image_digest=settings.image_digest,
        readiness=settings.readiness, deadline_minutes=settings.deadline_minutes,
        models=settings.models, orchestrator=settings.orchestrator,
        subagent=settings.subagent, updated_at=settings.updated_at,
    )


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
    required_checks: list[list[str]] = Field(default_factory=list)
    image_digest: str | None = None
    readiness: Readiness = Field(default_factory=Readiness)
    schedule_time: str = "09:00"
    timezone: Literal["Asia/Kolkata"] = "Asia/Kolkata"
    grace_minutes: int = Field(default=30, ge=0, le=1440)
    deadline_minutes: int = Field(default=90, ge=1, le=1440)
    models: list[ModelSelection] = Field(default_factory=list)
    orchestrator: ModelSelection | None = None
    subagent: ModelSelection | None = None
    issue_labels: list[str] = Field(default_factory=list)
    enabled: bool = False
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        return _validate_schedule_time(value)

    @field_validator("required_checks")
    @classmethod
    def validate_required_checks(cls, value: list[list[str]]) -> list[list[str]]:
        return _validate_required_checks(value)

    @model_validator(mode="after")
    def role_selections_together(self):
        if (self.orchestrator is None) != (self.subagent is None):
            raise ValueError(
                "Orchestrator and Subagent models must be configured together"
            )
        return self


class TaskCreate(BaseModel):
    name: str
    repo: str
    branch: str | None = None
    skill: str = ""
    prompt: str = ""
    files: dict[str, str] = Field(default_factory=dict)
    dockerfile: str = ""
    required_tools: list[ToolRequirement] = Field(default_factory=list)
    required_checks: list[list[str]] = Field(default_factory=list)
    schedule_time: str = "09:00"
    grace_minutes: int = 30
    deadline_minutes: int = 90
    models: list[ModelSelection] = Field(default_factory=list)
    orchestrator: ModelSelection | None = None
    subagent: ModelSelection | None = None
    issue_labels: list[str] = Field(default_factory=list)

    @field_validator("schedule_time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        return _validate_schedule_time(value)

    @field_validator("required_checks")
    @classmethod
    def validate_required_checks(cls, value: list[list[str]]) -> list[list[str]]:
        return _validate_required_checks(value)

    @model_validator(mode="after")
    def role_selections_together(self):
        if (self.orchestrator is None) != (self.subagent is None):
            raise ValueError(
                "Orchestrator and Subagent models must be configured together"
            )
        return self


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


class IssueSummary(BaseModel):
    """One open Issue in the retained snapshot shared by List and Dependencies."""
    number: int
    title: str
    state: str = "open"
    labels: list[str] = Field(default_factory=list)
    updated_at: str = ""
    url: str = ""
    ready: bool = False
    blocked: bool = False
    in_cycle: bool = False


class IssueDependencyGraph(BaseModel):
    repo: str
    nodes: list[DependencyNode] = Field(default_factory=list)
    edges: list[DependencyEdge] = Field(default_factory=list)
    cycles: list[list[str]] = Field(default_factory=list)
    mermaid: str = ""
    open_issues: int = 0
    issues: list[IssueSummary] = Field(default_factory=list)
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


class Run(ExecutionRecoveryFields):
    id: str
    task_id: str
    task_revision: int
    source: Literal["scheduled", "manual", "resume", "restart"]
    status: RunStatus = "queued"
    issue: IssueSnapshot | None = None
    # An Issue Verification Session may authorize one implementation run explicitly.
    # The marker keeps that authorization distinct from Inbox ready-for-agent eligibility.
    source_session_id: str | None = None
    issue_authorized: bool = False
    verification_context: dict[str, Any] | None = None
    orchestrator: ModelSelection | None = None
    subagent: ModelSelection | None = None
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
    # The trusted publication operation owns one PR and one completion comment.
    # A resume chain inherits the original identity so retries never duplicate either.
    publication_id: str | None = None
    verification: list[dict[str, Any]] = Field(default_factory=list)
    comment_url: str | None = None
    comment_state: str | None = None
    failed_stage: str | None = None
    resume_of: str | None = None
    restart_of: str | None = None
    # Normalized T3 shell projection for the run canvas. Kept out of list responses.
    orchestration: dict[str, Any] | None = None

    @model_validator(mode="after")
    def role_selections_together(self):
        if (self.orchestrator is None) != (self.subagent is None):
            raise ValueError(
                "Orchestrator and Subagent models must be configured together"
            )
        return self
