"""Typed section models for the Orchestration Spec."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sandbox.model_fallback._models import Policy as FallbackPolicy


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Delegate(StrictModel):
    provider: str = Field(description="Registered Provider used for delegation.")
    model: str = Field(description="Provider model identifier.")
    effort: str = Field(description="Provider-specific effort setting.")


class Native(StrictModel):
    claude: str | None = None
    codex: str | None = None


class Role(StrictModel):
    delegate: Delegate = Field(description="Cross-provider delegation target.")
    native: Native | None = Field(default=None, description="In-harness model for native subagents.")
    fallback: list[Delegate] = Field(default_factory=list, description="Ordered alternate delegation targets.")


class Subagents(StrictModel):
    roles: dict[str, Role] = Field(description="Named Subagent Roles.")
    force_subagent_model: str | Literal["off"] = Field(description="Claude Code global subagent model override, or off.")

    @model_validator(mode="after")
    def role_names_unique(self):
        if len(self.roles) != len(set(self.roles)):
            raise ValueError("Role names must be unique")
        return self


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


class T3(StrictModel):
    default_thread_env_mode: str = Field(description="Default environment mode for new T3 threads.")
    driver_order: list[str] = Field(description="Ordered T3 provider drivers.")
    models: list[T3Model] = Field(description="Curated Automation model choices and effort defaults.")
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
    options: list[WritingOption] | None = None


class Models(StrictModel):
    builder: list[BuilderModel] = Field(description="Maintainer-curated Builder model catalog.")
    writing: list[ModelEntry] = Field(description="Writing Model catalog entries.")


class WritingModel(StrictModel):
    selected: str = Field(description="ID of the selected Writing Model catalog entry.")


class Fallback(FallbackPolicy):
    """The existing, explicit Model Fallback policy contract."""


class Prompts(StrictModel):
    work_on_issues_template: str = Field(min_length=1, max_length=20000, description="Work on Issues Template used by the Builder.")
    issue_improvement_prompt: str = Field(min_length=1, max_length=8000, description="Editorial prompt used to improve GitHub issues.")


class OpenCode(StrictModel):
    settings: dict[str, Any] = Field(description="Non-secret OpenCode MCP and formatter settings.")


class CustomizedSection(StrictModel):
    content: dict[str, Any]
    default_hash: str
    saved_at: str


class AgentConfigRecord(StrictModel):
    migrated: bool = False
    sections: dict[str, CustomizedSection] = Field(default_factory=dict)


class Section:
    def __init__(self, name: str, model: type[BaseModel], title: str, description: str):
        self.name, self.model, self.title, self.description = name, model, title, description


SECTIONS = (
    Section("subagents", Subagents, "Subagents", "Subagent roles and delegation behavior."),
    Section("t3", T3, "T3", "T3 thread defaults and curated automation model choices."),
    Section("models", Models, "Models", "Builder and Writing Model catalogs."),
    Section("writing_model", WritingModel, "Writing Model", "Selected Writing Model catalog entry."),
    Section("fallback", Fallback, "Fallback", "Model Fallback policy defaults."),
    Section("prompts", Prompts, "Prompts", "Work on Issues and Issue Improvement prompts."),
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
