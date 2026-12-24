"""Typed section models for the Orchestration Spec."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class T3Model(StrictModel):
    provider: str
    model: str
    label: str
    option_key: str
    options: list[str]
    default_option: str


class T3Favorite(StrictModel):
    provider: str = Field(description="T3 provider instance, such as opencode.")
    model: str = Field(description="Model identifier as T3 lists it, such as opencode-go/deepseek-v4.1-flash.")


class T3AutoSettle(StrictModel):
    inactive_days: int | None = Field(
        ge=1,
        description="Days without activity before a sidebar thread settles automatically; null never settles inactive threads.",
    )
    on_merge: bool = Field(description="Settle a thread when its pull request merges.")
    keep_pull_requests: bool = Field(
        description="While inactivity settling is on, keep threads that have a pull request."
    )


class T3(StrictModel):
    default_thread_env_mode: str = Field(description="Default environment mode for new T3 threads.")
    driver_order: list[str] = Field(description="Ordered T3 provider drivers.")
    auto_settle: T3AutoSettle | None = Field(
        default=None,
        description="T3 Code's automatic settling of inactive and merged sidebar threads. Omit it to leave T3 Code's own defaults (7 days and settle on merge).",
    )
    models: list[T3Model] = Field(description="Curated model choices and effort defaults.")
    favorites: list[T3Favorite] = Field(
        default_factory=list, description="Models starred in the T3 Code model menu of a new sandbox."
    )


class BuilderOption(StrictModel):
    id: str
    label: str


class BuilderModel(StrictModel):
    provider: str
    model: str
    label: str
    is_default: bool = False
    thought_levels: list[BuilderOption] = Field(default_factory=list)
    default_thought_level: str | None = None


class WritingOption(StrictModel):
    id: str
    value: str


class ModelEntry(StrictModel):
    id: str
    provider: str
    model: str
    label: str
    option_key: str | None = None
    efforts: list[str] = Field(default_factory=list)
    default_effort: str | None = None
    options: list[WritingOption] | None = None


class WritingDelta(StrictModel):
    """The stored per-entry delta of ``models.writing`` (ADR 0235 decision 2)."""

    overrides: list[ModelEntry] = Field(
        default_factory=list,
        description="Replacements for built-in entries by ID; an override also pins its entry against a later built-in removal.",
    )
    additions: list[ModelEntry] = Field(default_factory=list, description="Operator-only entries whose IDs are not built in.")
    hidden: list[str] = Field(default_factory=list, description="Built-in entry IDs the operator removed.")


class Models(StrictModel):
    builder: list[BuilderModel] = Field(description="Maintainer-curated Builder model catalog.")
    writing: list[ModelEntry] = Field(description="Writing Model catalog entries.")


class BuilderCatalog(StrictModel):
    """The Settings Export content of a customized ``models`` section: the Builder catalog only (ADR 0235 decision 7)."""

    builder: list[BuilderModel] = Field(description="Maintainer-curated Builder model catalog.")


class WritingModel(StrictModel):
    selected: str = Field(description="ID of the selected Writing Model catalog entry.")
    effort: str | None = Field(default=None, description="Thinking effort for the selected Writing Model.")


class Prompts(StrictModel):
    issue_improvement_prompt: str = Field(min_length=1, max_length=8000, description="Editorial prompt used to improve GitHub issues.")


class OpenCode(StrictModel):
    settings: dict[str, Any] = Field(description="Non-secret OpenCode MCP and formatter settings.")


class CustomizedSection(StrictModel):
    content: dict[str, Any]
    default_hash: str
    saved_at: str


class AgentConfigRecord(StrictModel):
    migrated: bool = False
    opencode_model_added: bool = False
    # One-time conversion of a stored full models.writing copy into writing_delta (ADR 0235 decision 4).
    entry_deltas_migrated: bool = False
    writing_delta: WritingDelta = Field(default_factory=WritingDelta)
    # Built-in models.writing IDs that the one-time migration brought back, shown until the next models save (ADR 0235 decision 4).
    models_reappeared: list[str] = Field(default_factory=list)
    sections: dict[str, CustomizedSection] = Field(default_factory=dict)


class Section:
    def __init__(self, name: str, model: type[BaseModel], title: str, description: str):
        self.name, self.model, self.title, self.description = name, model, title, description


# Keys the Orchestration Spec retired (ADR 0239 decision 6). A stored copy is removed once and idempotently;
# no retired key is ever validated, and an import that carries one ignores it.
RETIRED_SECTIONS = ("subagents", "fallback")
RETIRED_PROMPT_KEYS = ("work_on_issues_template",)

SECTIONS = (
    Section("t3", T3, "T3", "T3 thread defaults and curated model choices."),
    Section("models", Models, "Models", "Builder and Writing Model catalogs."),
    Section("writing_model", WritingModel, "Writing Model", "Selected Writing Model catalog entry."),
    Section("prompts", Prompts, "Prompts", "Issue Improvement prompt."),
    Section("opencode", OpenCode, "OpenCode", "Non-secret OpenCode MCP and formatter settings."),
)


def validate_registry(sections=SECTIONS):
    names = [section.name for section in sections]
    if len(names) != len(set(names)):
        raise ValueError("Orchestration Spec section names must be unique")
    for section in sections:
        if not section.name or not isinstance(section.model, type) or not issubclass(section.model, BaseModel):
            raise ValueError(f"Section {section.name!r} needs a Pydantic model")
    return sections


REGISTRY = validate_registry()
SECTION_MODELS = {section.name: section.model for section in REGISTRY}
