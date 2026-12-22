"""Factory Settings record: Writing Model, Default Repository and the editable Scratchpad texts (ADR 0123, 0128)."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from sandbox.agent_config._core import load_default, normalize_legacy_writing_model

SEED_REPOSITORY = "software-factory"
_SINGLETON = "factory_settings"
# Smaller than the template cap: the whole Improve request (prompt, draft, answers and repository
# templates) must fit the Writing Model's 32,000-character input limit.
ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH = 8_000


def _default_writing_entry() -> str:
    return load_default()["writing_model"]["selected"]

DEFAULT_ISSUE_IMPROVEMENT_PROMPT = load_default()["prompts"]["issue_improvement_prompt"]


class FactorySettings(BaseModel):
    """One record; ``default_repository_set`` separates "never configured" from "cleared"."""

    model_config = ConfigDict(extra="ignore")
    writing_model: str = Field(default_factory=_default_writing_entry)
    default_repository: str | None = None
    default_repository_set: bool = False
    # Retired by ADR 0239 decision 5 and never written. Kept only so a stored record still loads and
    # settings transfer can read the field until its own retirement slice removes it.
    work_on_issues_template: str | None = None
    # None follows DEFAULT_ISSUE_IMPROVEMENT_PROMPT for the same reason.
    issue_improvement_prompt: str | None = None
    updated_at: str | None = None


def effective_default_repository(settings: FactorySettings, org: str | None) -> str | None:
    """The saved repository, or the seeded ``<org>/software-factory`` until an operator saves."""
    if settings.default_repository_set:
        return settings.default_repository
    return f"{org}/{SEED_REPOSITORY}" if org else None


def _normalized(text: str, default: str, name: str, limit: int) -> str | None:
    """Validate an edited text; text identical to the built-in default is stored as "use the default"."""
    if not text.strip():
        raise ValueError(f"The {name} cannot be empty")
    if len(text) > limit:
        raise ValueError(f"The {name} is longer than {limit} characters")
    return None if text.strip() == default.strip() else text


def normalized_issue_improvement_prompt(text: str) -> str | None:
    return _normalized(text, DEFAULT_ISSUE_IMPROVEMENT_PROMPT, "Issue Improvement Prompt",
                       ISSUE_IMPROVEMENT_PROMPT_MAX_LENGTH)


class FactorySettingsMixin:
    """Single-record persistence on the Factory State Store; last write wins."""

    def get_factory_settings(self) -> FactorySettings:
        with self._tx(read_only=True) as conn:
            record = self._db_get_singleton(conn, _SINGLETON, FactorySettings) or FactorySettings()
        # This compatibility record remains a migration/export source; runtime consumers
        # resolve moved settings through get_agent_config().
        default_doc = load_default()
        normalized = normalize_legacy_writing_model(
            {"selected": record.writing_model}, default_doc["models"]["writing"]
        )["selected"]
        if normalized != record.writing_model:
            record = record.model_copy(update={"writing_model": normalized})
        writing_ids = {entry["id"] for entry in default_doc["models"]["writing"]}
        if record.writing_model not in writing_ids:
            record = record.model_copy(update={"writing_model": _default_writing_entry()})
        return record

    def save_factory_settings(
        self, writing_model: str, default_repository: str | None,
        issue_improvement_prompt: str | None = None, writing_effort: str | None = None,
    ) -> FactorySettings:
        """Replace the record. A None prompt means the built-in default."""
        current_spec = self.get_agent_config()[0]
        catalog_ids = {entry["id"] for entry in current_spec["models"]["writing"]}
        if writing_model not in catalog_ids:
            raise ValueError(f"Unknown Writing Model '{writing_model}'")
        if issue_improvement_prompt is not None:
            issue_improvement_prompt = normalized_issue_improvement_prompt(issue_improvement_prompt)
        stamp = datetime.now(timezone.utc).isoformat()
        record = FactorySettings(
            writing_model=writing_model, default_repository=default_repository or None,
            default_repository_set=True, issue_improvement_prompt=issue_improvement_prompt, updated_at=stamp,
        )
        with self._tx() as conn:
            self._db_put_singleton(conn, _SINGLETON, record, updated_at=stamp)
        default_doc = load_default()
        prompts = default_doc["prompts"]
        effort = writing_effort
        if effort is None:
            if writing_model == current_spec["writing_model"]["selected"]:
                effort = current_spec["writing_model"].get("effort")
            elif writing_model == default_doc["writing_model"]["selected"]:
                effort = default_doc["writing_model"].get("effort")
        self.save_agent_config({
            "writing_model": {"selected": writing_model, **({"effort": effort} if effort is not None else {})},
            "prompts": {
                "issue_improvement_prompt": issue_improvement_prompt or prompts["issue_improvement_prompt"],
            },
        })
        return record
