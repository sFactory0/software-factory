"""Factory Settings record: the Writing Model and Default Repository, shared by all operators."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict

from shared.writing_model import DEFAULT_ENTRY, ENTRIES

SEED_REPOSITORY = "software-factory"
_SINGLETON = "factory_settings"


class FactorySettings(BaseModel):
    """One record; ``default_repository_set`` separates "never configured" from "cleared"."""

    model_config = ConfigDict(extra="ignore")
    writing_model: str = DEFAULT_ENTRY
    default_repository: str | None = None
    default_repository_set: bool = False
    updated_at: str | None = None


def effective_default_repository(settings: FactorySettings, org: str | None) -> str | None:
    """The saved repository, or the seeded ``<org>/software-factory`` until an operator saves."""
    if settings.default_repository_set:
        return settings.default_repository
    return f"{org}/{SEED_REPOSITORY}" if org else None


class FactorySettingsMixin:
    """Single-record persistence on the Factory State Store; last write wins."""

    def get_factory_settings(self) -> FactorySettings:
        with self._tx(read_only=True) as conn:
            record = self._db_get_singleton(conn, _SINGLETON, FactorySettings) or FactorySettings()
        # A stored entry that was later retired from the catalog falls back to the default.
        if record.writing_model not in ENTRIES:
            record = record.model_copy(update={"writing_model": DEFAULT_ENTRY})
        return record

    def save_factory_settings(self, writing_model: str, default_repository: str | None) -> FactorySettings:
        if writing_model not in ENTRIES:
            raise ValueError(f"Unknown Writing Model '{writing_model}'")
        stamp = datetime.now(timezone.utc).isoformat()
        record = FactorySettings(
            writing_model=writing_model, default_repository=default_repository or None,
            default_repository_set=True, updated_at=stamp,
        )
        with self._tx() as conn:
            self._db_put_singleton(conn, _SINGLETON, record, updated_at=stamp)
        return record
