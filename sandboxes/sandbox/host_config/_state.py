"""The two stored records and their atomic transitions, including the import-once step."""

import logging
import os
import secrets
from collections.abc import Callable, Mapping
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field

from sandbox._time import now_iso

from ._errors import Rejected
from ._registry import Key

SETTINGS_RECORD = "host_settings"
CREDENTIALS_RECORD = "host_credentials"

logger = logging.getLogger(__name__)
_T = TypeVar("_T")


class Entry(BaseModel):
    # repr=False keeps a value out of tracebacks and accidental log lines.
    value: str = Field(repr=False)
    imported: bool = False
    updated_at: str = Field(default_factory=now_iso)


class ModalProfileEntry(BaseModel):
    """One stored Modal Profile; repr=False keeps its token out of tracebacks and accidental log lines."""

    name: str
    token_id: str = Field(repr=False)
    token_secret: str = Field(repr=False)
    environment: str | None = None
    default: bool = False
    imported: bool = False
    updated_at: str = Field(default_factory=now_iso)


class Record(BaseModel):
    """``seeded`` lists the keys whose import-once decision is made, so a removal is never undone.

    ``modal_profiles`` (the credentials record only) holds the Modal Profiles; ``modal_seeded`` is the same
    import-once decision for the MODAL_TOKENS variable.
    """

    model_config = ConfigDict(extra="ignore")
    seeded: list[str] = Field(default_factory=list)
    entries: dict[str, Entry] = Field(default_factory=dict)
    modal_seeded: bool = False
    modal_profiles: list[ModalProfileEntry] = Field(default_factory=list)


def record_name(key: Key) -> str:
    return CREDENTIALS_RECORD if key.secret else SETTINGS_RECORD


def _protect_files(store) -> None:
    for suffix in ("", "-wal", "-shm"):
        path = store.db_path.with_name(store.db_path.name + suffix)
        if path.exists():
            path.chmod(0o600)


def modify(store, name: str, transition: Callable[[Record], _T]) -> _T:
    with store._tx() as conn:
        _protect_files(store)
        current = store._db_get_singleton(conn, name, Record)
        record = current.model_copy(deep=True) if current else Record()
        result = transition(record)
        if record != current:
            store._db_put_singleton(conn, name, record)
        return result


def _bare_domain(value: str) -> str:
    return value.lower().removeprefix("https://").removeprefix("http://").rstrip("/")


def _is_derived(key: Key, value: str) -> bool:
    """Whether ``value`` is only what consumers derive anyway, so storing it would pin a default as an override."""
    derived = key.derived() if key.derived else None
    return derived is not None and _bare_domain(value) == _bare_domain(derived)


def seed(record: Record, key: Key, environ: Mapping[str, str]) -> None:
    """Import the first non-empty valid environment value, offline, once per key."""
    if key.name in record.seeded:
        return
    record.seeded.append(key.name)
    if key.name in record.entries:
        return
    for variable in key.seed_env:
        raw = (environ.get(variable) or "").strip()
        if not raw:
            continue
        try:
            value = key.validate(raw)
        except Rejected:
            # Name the variable, never its value: it may be a credential.
            logger.warning("Ignoring %s: not a valid value for host configuration key %s.", variable, key.name)
            continue
        if not _is_derived(key, value):
            record.entries[key.name] = Entry(value=value, imported=True)
        return


def read(store, key: Key, environ: Mapping[str, str] | None = None) -> Entry | None:
    """The stored entry for ``key``, importing the environment seed first when it has not been decided yet."""
    name = record_name(key)
    with store._tx(read_only=True) as conn:
        record = store._db_get_singleton(conn, name, Record)
    if record is not None and key.name in record.seeded:
        entry = record.entries.get(key.name)
        if entry is not None or not key.generated:
            return entry

    def transition(current: Record) -> Entry | None:
        seed(current, key, os.environ if environ is None else environ)
        if key.generated and key.name not in current.entries:
            # Created once, inside the same transaction as the import decision, so it is stable across restarts.
            current.entries[key.name] = Entry(value=secrets.token_urlsafe(32))
        return current.entries.get(key.name)

    return modify(store, name, transition)
