"""Shared state, constants, and client helpers for the Drive backup service."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sandbox.age_passphrase import InvalidPassphrase, NotDecryptable
from sandbox.t3_usage import UsageStoreBusy

from . import _state
from ._crypto import BackupCryptoError, KeyFileCipher
from ._google import DriveError, DriveRejected, GoogleDriveClient

logger = logging.getLogger(__name__)

RETENTION = 30
SCHEDULE_HOUR_UTC = 3
MAX_BACKUP_ATTEMPTS = 5
RETRY_SECONDS = (300, 900, 1800, 3600)
PREVIEW_TTL_SECONDS = 30 * 60
OAUTH_TTL_SECONDS = 10 * 60
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
CALLBACK_PATH = "/api/drive-backup/callback"
DASHBOARD_RETURN = "/settings?section=backup-transfer"


def _default_client(client_id: str, client_secret: str) -> GoogleDriveClient:
    return GoogleDriveClient(client_id, client_secret)


@dataclass
class _RestorePreview:
    token: str
    staged: Any
    hold: object
    passphrase: str
    name: str
    size: int
    source: str
    summary: dict[str, Any]
    expires_at: datetime


class BaseDriveBackup:
    """Shared dependencies and small helpers; the connection, backup, and restore behaviour lives in mixins."""

    def __init__(
        self,
        store,
        *,
        cipher: KeyFileCipher | None = None,
        client_factory: Callable[[str, str], Any] = _default_client,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.state_root = Path(store.root_dir)
        self.cipher = cipher or KeyFileCipher(self.state_root)
        self.client_factory = client_factory
        self._now = now or (lambda: datetime.now(UTC))
        from sandbox.t3_usage import T3UsageStore

        self.usage = T3UsageStore(self.state_root)
        self._previews: dict[str, _RestorePreview] = {}
        self._preview_lock = threading.RLock()
        self._thread: Any = None
        self._thread_lock = threading.Lock()

    def _running(self, record: _state.DriveBackupRecord) -> bool:
        started = _state.parse_iso(record.running_started_at)
        return started is not None and (self._now() - started).total_seconds() < 7200

    def _client(self, record: _state.DriveBackupRecord) -> Any:
        secret = self.cipher.decrypt_text(record.client_secret_encrypted)
        if not record.client_id or not secret:
            raise DriveRejected("Add a Google OAuth client ID and secret first.")
        return self.client_factory(record.client_id, secret)

    @contextmanager
    def _drive(self, record: _state.DriveBackupRecord) -> Iterator[Any]:
        client = self._client(record)
        token = self.cipher.decrypt_text(record.refresh_token_encrypted)
        if token:
            client.set_refresh_token(token)
        try:
            yield client
        finally:
            _close(client)

    @staticmethod
    def _iso(moment: datetime) -> str:
        return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _account_or_empty(client: Any) -> dict[str, str]:
    try:
        account = client.get_account()
    except DriveError:
        return {"email": "", "name": ""}
    return {
        "email": str(account.get("email") or ""),
        "name": str(account.get("name") or ""),
    }


def _close(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        close()


def _safe_error(exc: Exception) -> str:
    if isinstance(
        exc,
        (DriveError, BackupCryptoError, NotDecryptable, InvalidPassphrase, UsageStoreBusy, FileNotFoundError, ValueError),
    ):
        return str(exc)
    return "The Google Drive backup failed unexpectedly."
