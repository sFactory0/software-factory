"""Factory Settings record: Writing Model, Default Repository and Work on Issues Template (ADR 0123)."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict

from shared.writing_model import DEFAULT_ENTRY, ENTRIES

SEED_REPOSITORY = "software-factory"
_SINGLETON = "factory_settings"
WORK_ON_ISSUES_MAX_LENGTH = 20_000

# The built-in Work on Issues Template. ``{{issues}}`` becomes one "- #N Title — URL" line per
# selected issue when the Scratchpad hands the selection to the Builder.
DEFAULT_WORK_ON_ISSUES_TEMPLATE = """Work on the GitHub issues listed below, one at a time and in the order given. They all belong to this repository.

{{issues}}

For each issue:
1. Read it in full, including its comments, with `gh issue view <number> --comments`.
2. If it is too unclear to implement without guessing, skip it and note what is missing.
3. Otherwise implement it, add or update tests that cover the change, and run the relevant test suites.
4. Commit the work for that issue in its own commit whose message mentions the issue number.

When every issue has been handled, push this branch and open one pull request. Its description must contain a `Closes #<number>` line for each issue you finished and must not close skipped issues.

Finish with a short summary that lists each issue as done or skipped, with the reason for every skipped issue.
"""


class FactorySettings(BaseModel):
    """One record; ``default_repository_set`` separates "never configured" from "cleared"."""

    model_config = ConfigDict(extra="ignore")
    writing_model: str = DEFAULT_ENTRY
    default_repository: str | None = None
    default_repository_set: bool = False
    # None follows DEFAULT_WORK_ON_ISSUES_TEMPLATE, so improvements to the default reach it.
    work_on_issues_template: str | None = None
    updated_at: str | None = None


def effective_default_repository(settings: FactorySettings, org: str | None) -> str | None:
    """The saved repository, or the seeded ``<org>/software-factory`` until an operator saves."""
    if settings.default_repository_set:
        return settings.default_repository
    return f"{org}/{SEED_REPOSITORY}" if org else None


def effective_work_on_issues_template(settings: FactorySettings) -> str:
    """The saved Work on Issues Template, or the built-in default."""
    return settings.work_on_issues_template or DEFAULT_WORK_ON_ISSUES_TEMPLATE


def normalized_work_on_issues_template(text: str) -> str | None:
    """Validate an edited template; text identical to the default is stored as "use the default"."""
    if not text.strip():
        raise ValueError("The Work on Issues Template cannot be empty")
    if len(text) > WORK_ON_ISSUES_MAX_LENGTH:
        raise ValueError(f"The Work on Issues Template is longer than {WORK_ON_ISSUES_MAX_LENGTH} characters")
    return None if text.strip() == DEFAULT_WORK_ON_ISSUES_TEMPLATE.strip() else text


class FactorySettingsMixin:
    """Single-record persistence on the Factory State Store; last write wins."""

    def get_factory_settings(self) -> FactorySettings:
        with self._tx(read_only=True) as conn:
            record = self._db_get_singleton(conn, _SINGLETON, FactorySettings) or FactorySettings()
        # A stored entry that was later retired from the catalog falls back to the default.
        if record.writing_model not in ENTRIES:
            record = record.model_copy(update={"writing_model": DEFAULT_ENTRY})
        return record

    def save_factory_settings(
        self, writing_model: str, default_repository: str | None,
        work_on_issues_template: str | None = None,
    ) -> FactorySettings:
        """Replace the record. ``work_on_issues_template`` None means the built-in default."""
        if writing_model not in ENTRIES:
            raise ValueError(f"Unknown Writing Model '{writing_model}'")
        if work_on_issues_template is not None:
            work_on_issues_template = normalized_work_on_issues_template(work_on_issues_template)
        stamp = datetime.now(timezone.utc).isoformat()
        record = FactorySettings(
            writing_model=writing_model, default_repository=default_repository or None,
            default_repository_set=True, work_on_issues_template=work_on_issues_template,
            updated_at=stamp,
        )
        with self._tx() as conn:
            self._db_put_singleton(conn, _SINGLETON, record, updated_at=stamp)
        return record
