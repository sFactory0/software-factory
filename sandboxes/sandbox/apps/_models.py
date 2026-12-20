"""Domain schemas and launch step helpers for Factory Apps."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, cast

from pydantic import BaseModel, Field, model_validator

from ._prompts import (  # noqa: F401
    MAX_SLUG_LENGTH,
    MAX_TITLE_LENGTH,
    AppTemplateKind,
    build_direct_chat_url,
    build_initial_thread_prompt,
    derive_app_slug,
    derive_app_title,
    derive_worktree_branch,
)
from ._stages import STAGES, resumable_statuses
from ._workspace import shared_repo_base_dir
from sandbox.config import DEFAULT_METRO_PORT, DEFAULT_T3_PORT, DEFAULT_XFCE_PORT
from shared.image import DEFAULT_T3_USAGE_VOLUME
from sandbox.model_fallback import Choice, EnrollmentRequest

DEFAULT_APP_BASE_PORT = 3001


def _default_builder_entry_for(catalog: list[dict]) -> dict:
    """Returns the marked builder default, or the first catalog entry as a fallback."""
    return next((row for row in catalog if row.get("is_default")), catalog[0])


def _default_builder_entry(catalog: list[dict] | None = None) -> dict:
    """Returns a builder default from a catalog or the Built-in Default."""
    from sandbox.agent_config._core import load_default

    selected_catalog = catalog or load_default()["models"]["builder"]
    return _default_builder_entry_for(selected_catalog)

MAX_LAUNCH_LOG_LINES = 80

LaunchStatus = Literal[
    "queued",
    "launching_sandbox",
    "scaffolding_workspace",
    "waiting_t3",
    "starting_thread",
    "ready",
    "failed",
]

RESUMABLE_STEPS: tuple[LaunchStatus, ...] = cast(tuple[LaunchStatus, ...], resumable_statuses())


def utc_now_iso() -> str:
    """Returns the current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()



class ModelOption(BaseModel):
    """Selectable option value for a model capability (e.g. thought_level)."""

    id: str
    label: str


class ModelChoice(BaseModel):
    """Model metadata advertised to the homepage model picker."""

    provider: str
    model: str
    label: str
    is_default: bool = False
    thought_levels: list[ModelOption] = Field(default_factory=list)
    default_thought_level: str | None = None


class CreateAppPayload(BaseModel):
    """HTTP payload submitted from the builder homepage to launch a Factory App."""

    prompt: str = ""
    name: str | None = None
    repo: str | None = None
    branch: str | None = None
    template: AppTemplateKind = "nextjs"
    web_app: bool | None = None
    grill_with_docs: bool = False
    mobile_app: bool = False
    vm: bool = True
    memory: int | None = 1
    testing: bool = False
    full_clone: bool = False
    metro_port: int = DEFAULT_METRO_PORT
    modal: bool = True
    sops: bool = True
    react_native: bool = False
    no_cloudflare: bool = True
    xfce: bool = False
    xfce_port: int = DEFAULT_XFCE_PORT
    xfce_password: str | None = None
    pipeline: bool = False
    profile: str | None = None
    sandbox_id: str | None = None
    adoption_sha256: str | None = None
    provider: str = Field(default_factory=lambda: _default_builder_entry()["provider"])
    model: str = Field(default_factory=lambda: _default_builder_entry()["model"])
    thought_level: str | None = None
    fallback: EnrollmentRequest = Field(default_factory=EnrollmentRequest)

    @model_validator(mode="after")
    def _validate_inputs(self) -> CreateAppPayload:
        self.prompt = (self.prompt or "").strip()
        self.repo = self.repo.strip() if self.repo and self.repo.strip() else None
        self.branch = self.branch.strip() if self.branch and self.branch.strip() else None
        self.name = self.name.strip() if self.name and self.name.strip() else None
        self.sandbox_id = self.sandbox_id.strip() if self.sandbox_id and self.sandbox_id.strip() else None
        self.xfce_password = self.xfce_password.strip() if self.xfce_password and self.xfce_password.strip() else None
        if self.repo is None and not self.prompt:
            raise ValueError("Prompt must not be empty.")
        if self.xfce:
            self.vm = True
        if not self.vm:
            if "memory" in self.model_fields_set and self.memory is not None:
                raise ValueError("--memory can only be used with VM Sandbox mode.")
            self.memory = None
        elif self.memory is not None and self.memory < 1:
            raise ValueError("--memory must be at least 1 GB.")
        return self

    def resolved_web_app(self) -> bool:
        """Returns explicit web_app choice, or defaults to True only for scratch Next.js apps."""
        if self.web_app is not None:
            return self.web_app
        return self.repo is None and self.template == "nextjs"


class LaunchStep(BaseModel):
    """Single progress stage shown during Launch Request provisioning."""

    key: LaunchStatus
    label: str
    status: Literal["pending", "active", "done", "error"] = "pending"


class FactoryAppRecord(BaseModel):
    """Persistent state for a Factory App linking prompt/repo, workspace, sandbox, and T3 thread."""

    app_id: str
    slug: str
    title: str
    prompt: str = ""
    repo: str | None = None
    branch: str | None = None
    worktree_branch: str | None = None
    workspace_path: str | None = None
    repo_base_path: str | None = None
    template: AppTemplateKind = "nextjs"
    web_app: bool = True
    grill_with_docs: bool = False
    mobile_app: bool = False
    vm: bool = True
    memory: int | None = 1
    testing: bool = False
    full_clone: bool = False
    t3: bool = True
    no_t3_persist: bool = False
    t3_usage_volume: str = DEFAULT_T3_USAGE_VOLUME
    t3_port: int = DEFAULT_T3_PORT
    t3_ssh_host: str | None = None
    metro_port: int = DEFAULT_METRO_PORT
    modal: bool = True
    sops: bool = True
    browser: bool = False
    react_native: bool = False
    no_cloudflare: bool = True
    xfce: bool = False
    xfce_port: int = DEFAULT_XFCE_PORT
    xfce_password: str | None = None
    profile: str | None = None
    provider_instance_id: str | None = None
    provider: str = Field(default_factory=lambda: _default_builder_entry()["provider"])
    model: str = Field(default_factory=lambda: _default_builder_entry()["model"])
    thought_level: str | None = None
    fallback: EnrollmentRequest = Field(default_factory=EnrollmentRequest)
    fallback_sequence: list[Choice] = Field(default_factory=list)
    imported: bool = False
    fallback_error: str | None = None
    status: Literal["provisioning", "ready", "failed"] = "provisioning"
    latest_request_id: str | None = None
    failed_step: LaunchStatus | None = None
    workspace_ready: bool = False
    sandbox_id: str | None = None
    sandbox_name: str | None = None
    environment_id: str | None = None
    project_id: str | None = None
    thread_id: str | None = None
    t3_url: str | None = None
    chat_url: str | None = None
    database_name: str | None = None
    dev_port: int | None = None
    requested_sandbox_id: str | None = None
    adoption_sha256: str | None = None
    last_error: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class FactoryAppView(FactoryAppRecord):
    """Factory App projection enriched with live sandbox state and matching snapshots."""

    runtime_status: Literal["provisioning", "running", "stopped", "failed"] = "provisioning"
    snapshot_image_id: str | None = None
    snapshot_name: str | None = None
    snapshot_restorable: bool = False
    snapshot_launch_config: dict[str, Any] | None = None
    sandbox_snapshotable: bool = False


class LaunchRequestRecord(BaseModel):
    """Persistent state for a single idempotent Factory App Launch Request."""

    request_id: str
    app_id: str
    kind: Literal["create", "relaunch"] = "create"
    resume_from_step: LaunchStatus | None = None
    execution_started_at: str | None = None
    created_sandbox_id: str | None = None
    published_sandbox_id: str | None = None
    failed_step: LaunchStatus | None = None
    status: LaunchStatus = "queued"
    current_label: str = "Queued launch request"
    steps: list[LaunchStep] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

    def with_appended_logs(self, lines: list[str]) -> LaunchRequestRecord:
        """Returns a copy with trimmed launch log history appended."""
        if not lines:
            return self
        return self.model_copy(update={"logs": [*self.logs, *lines][-MAX_LAUNCH_LOG_LINES:]})

    def with_stage(
        self,
        status: LaunchStatus,
        label: str,
        *,
        log_lines: list[str] | None = None,
        error: str | None = None,
        failed_step: LaunchStatus | None = None,
    ) -> LaunchRequestRecord:
        """Returns a copy advancing step timeline, logs, and the terminal error field."""
        base_steps = self.steps or initial_launch_steps()
        next_steps = fail_launch_steps(base_steps) if status == "failed" else advance_launch_steps(base_steps, status)
        next_logs = [*self.logs, *(log_lines or [])][-MAX_LAUNCH_LOG_LINES:]
        return self.model_copy(
            update={
                "status": status,
                "current_label": label,
                "steps": next_steps,
                "logs": next_logs,
                "error": error,
                "failed_step": failed_step if status == "failed" else None,
            }
        )


class LaunchStatusResponse(BaseModel):
    """Response returned by GET /api/launches/{request_id}."""

    request: LaunchRequestRecord
    app: FactoryAppRecord | None = None


class OpenAppResponse(BaseModel):
    """Response returned by POST /api/apps/{app_id}/open."""

    app_id: str
    handoff_url: str
    chat_url: str


STEP_DEFINITIONS: tuple[tuple[LaunchStatus, str], ...] = cast(
    tuple[tuple[LaunchStatus, str], ...],
    tuple((entry.status, entry.step_label) for entry in STAGES),
)

def resolve_default_thought_level(
    provider: str,
    model: str,
    explicit: str | None = None,
    catalog: list[dict] | None = None,
) -> str | None:
    """Returns explicit thought_level when provided, else the catalog default for provider/model."""
    clean = (explicit or "").strip()
    if clean:
        return clean
    if catalog is None:
        from sandbox.agent_config._core import load_default

        catalog = load_default()["models"]["builder"]
    for choice in catalog:
        if choice["provider"] == provider and choice["model"] == model:
            return choice.get("default_thought_level")
    return None


def build_factory_app_record(
    payload: CreateAppPayload,
    *,
    app_id: str,
    request_id: str,
    repo_full: str | None,
    builder_catalog: list[dict] | None = None,
) -> FactoryAppRecord:
    """Constructs a FactoryAppRecord from a validated CreateAppPayload and resolved repo."""
    slug = derive_app_slug(payload.prompt, payload.name, repo=repo_full)
    title = derive_app_title(payload.prompt, payload.name, repo=repo_full)
    profile = payload.profile or None
    web_app = payload.resolved_web_app()
    mobile_app = bool(payload.mobile_app) if (repo_full is None and payload.template == "nextjs") else False
    effective_vm = bool(payload.vm or payload.xfce)
    effective_rn = bool(payload.react_native or mobile_app)
    effective_memory = payload.memory if effective_vm else None
    provider, model = payload.provider, payload.model
    if builder_catalog is not None:
        default_entry = _default_builder_entry(builder_catalog)
        if "provider" not in payload.model_fields_set:
            provider = default_entry["provider"]
        if "model" not in payload.model_fields_set:
            model = default_entry["model"]
    thought_level = resolve_default_thought_level(provider, model, payload.thought_level, builder_catalog)
    repo_base_path = shared_repo_base_dir(repo_full) if repo_full else None
    worktree_branch = derive_worktree_branch(slug, app_id) if repo_full else None
    return FactoryAppRecord(
        app_id=app_id,
        slug=slug,
        title=title,
        prompt=payload.prompt,
        repo=repo_full,
        branch=payload.branch if repo_full else None,
        worktree_branch=worktree_branch,
        repo_base_path=repo_base_path,
        template=payload.template,
        web_app=web_app,
        grill_with_docs=payload.grill_with_docs,
        mobile_app=mobile_app,
        vm=effective_vm,
        memory=effective_memory,
        testing=payload.testing,
        full_clone=payload.full_clone,
        metro_port=payload.metro_port,
        modal=payload.modal,
        sops=payload.sops,
        react_native=effective_rn,
        no_cloudflare=payload.no_cloudflare,
        xfce=payload.xfce,
        xfce_port=payload.xfce_port,
        xfce_password=payload.xfce_password,
        profile=profile,
        requested_sandbox_id=payload.sandbox_id,
        adoption_sha256=payload.adoption_sha256,
        provider=provider,
        model=model,
        thought_level=thought_level,
        status="provisioning",
        latest_request_id=request_id,
    )


def initial_launch_steps(*, resume_from: LaunchStatus | None = None) -> list[LaunchStep]:
    """Builds the ordered Launch Request step list, pre-completing steps before resume_from."""
    order = [key for key, _ in STEP_DEFINITIONS]
    resume_idx = order.index(resume_from) if resume_from in order else 0
    return [
        LaunchStep(key=key, label=label, status="done" if i < resume_idx else "pending")
        for i, (key, label) in enumerate(STEP_DEFINITIONS)
    ]


def advance_launch_steps(steps: list[LaunchStep], active_key: LaunchStatus) -> list[LaunchStep]:
    """Marks steps prior to active_key as done and active_key as active (or all done on ready)."""
    order = [key for key, _ in STEP_DEFINITIONS]
    if active_key == "ready":
        return [s.model_copy(update={"status": "done"}) for s in steps]
    if active_key not in order:
        return steps
    active_idx = order.index(active_key)
    return [
        s.model_copy(update={"status": "done" if i < active_idx else ("active" if i == active_idx else "pending")})
        for i, s in enumerate(steps)
    ]


def fail_launch_steps(steps: list[LaunchStep]) -> list[LaunchStep]:
    """Marks the active (or final) Launch Request step as errored."""
    out: list[LaunchStep] = []
    marked = False
    for step in steps:
        if step.status == "active":
            out.append(step.model_copy(update={"status": "error"}))
            marked = True
        else:
            out.append(step)
    if not marked and out:
        out[-1] = out[-1].model_copy(update={"status": "error"})
    return out
