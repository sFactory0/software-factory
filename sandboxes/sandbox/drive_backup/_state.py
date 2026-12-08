"""The single durable Google Drive backup record and its atomic transitions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel, ConfigDict

RECORD_NAME = "drive_backup"
_T = TypeVar("_T")


def now_iso() -> str:
    return (
        datetime.now(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)  # noqa: FURB162 - a naive value is stored as UTC


class DriveBackupRecord(BaseModel):
    """Encrypted values are harmless without the key file; no plaintext token or passphrase is stored."""

    model_config = ConfigDict(extra="ignore")

    client_id: str | None = None
    client_secret_encrypted: str | None = None
    refresh_token_encrypted: str | None = None
    account_email: str | None = None
    account_name: str | None = None
    folder_id: str | None = None
    folder_name: str = "Software Factory Backups"
    connected_at: str | None = None
    passphrase_encrypted: str | None = None

    oauth_state: str | None = None
    oauth_verifier_encrypted: str | None = None
    oauth_redirect_uri: str | None = None
    oauth_started_at: str | None = None

    last_attempt_at: str | None = None
    last_success_at: str | None = None
    last_error: str | None = None
    failure_count: int = 0
    next_attempt_at: str | None = None
    last_prune_error: str | None = None

    running_started_at: str | None = None
    running_trigger: str | None = None

    last_archive_id: str | None = None
    last_archive_name: str | None = None
    last_archive_created_at: str | None = None
    archive_count: int | None = None

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret_encrypted)

    @property
    def connected(self) -> bool:
        return bool(
            self.refresh_token_encrypted and self.folder_id and self.connected_at
        )


def read(store) -> DriveBackupRecord:
    with store._tx(read_only=True) as conn:
        return (
            store._db_get_singleton(conn, RECORD_NAME, DriveBackupRecord)
            or DriveBackupRecord()
        )


def modify(store, transition: Callable[[DriveBackupRecord], _T]) -> _T:
    with store._tx() as conn:
        current = store._db_get_singleton(conn, RECORD_NAME, DriveBackupRecord)
        record = current.model_copy(deep=True) if current else DriveBackupRecord()
        result = transition(record)
        if record != current:
            store._db_put_singleton(conn, RECORD_NAME, record)
        return result


def claim_run(store, trigger: str, *, stale_seconds: int = 7200) -> bool:
    """Atomically claim the one backup slot, recovering a stale claim left by a dead process."""
    now = now_iso()

    def transition(record: DriveBackupRecord) -> bool:
        started = parse_iso(record.running_started_at)
        if started is not None:
            age = (datetime.now(UTC) - started).total_seconds()
            if age < stale_seconds:
                return False
        record.running_started_at = now
        record.running_trigger = trigger
        record.last_attempt_at = now
        record.next_attempt_at = None
        return True

    return modify(store, transition)


def release_run(store, trigger: str) -> None:
    def transition(record: DriveBackupRecord) -> None:
        if record.running_trigger == trigger:
            record.running_started_at = None
            record.running_trigger = None

    modify(store, transition)
