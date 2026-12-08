"""Complete usage snapshots, retention, retries, and the daily scheduler decision."""

from __future__ import annotations

import logging
import secrets
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import _state
from ._base import (
    MAX_BACKUP_ATTEMPTS,
    RETENTION,
    RETRY_SECONDS,
    SCHEDULE_HOUR_UTC,
    _safe_error,
)
from ._google import FOLDER_NAME, DriveAuthError, archive_name
from ._state import DriveBackupRecord, now_iso, parse_iso

logger = logging.getLogger(__name__)


class BackupMixin:
    def start_backup(self, trigger: str = "manual") -> dict[str, Any]:
        if not _state.claim_run(self.store, trigger):
            return self.status()
        thread = threading.Thread(
            target=self._execute, args=(trigger,), name="drive-backup", daemon=True
        )
        with self._thread_lock:
            self._thread = thread
        thread.start()
        return self.status()


    def run_backup(self, trigger: str = "manual") -> dict[str, Any]:
        if not _state.claim_run(self.store, trigger):
            return self.status()
        self._execute(trigger)
        return self.status()


    def _execute(self, trigger: str) -> None:
        started_at = self._now()
        record = _state.read(self.store)
        try:
            if not record.connected:
                raise DriveAuthError("Google Drive is not connected.")
            passphrase = self.cipher.decrypt_text(record.passphrase_encrypted)
            if not passphrase:
                passphrase = secrets.token_urlsafe(24)
            with self._drive(record) as client:
                folder = client.ensure_folder(FOLDER_NAME)
                folder_id = folder["id"]
                name = archive_name(started_at)
                with tempfile.TemporaryDirectory(
                    prefix=".drive-backup-", dir=str(self.state_root)
                ) as tmp:
                    archive_path = Path(tmp) / name
                    self.usage.backup_archive(archive_path, passphrase)
                    uploaded = client.upload_archive(
                        folder_id, name, archive_path.read_bytes()
                    )
                archive_count, prune_error = self._prune(client, folder_id)
            encrypted_passphrase = (
                record.passphrase_encrypted or self.cipher.encrypt_text(passphrase)
            )
            success_at = now_iso()
            next_attempt = self._iso(self._next_daily(self._now()))

            def succeed(current: DriveBackupRecord) -> None:
                current.folder_id = folder_id
                current.folder_name = folder["name"] or FOLDER_NAME
                current.passphrase_encrypted = encrypted_passphrase
                current.last_success_at = success_at
                current.last_error = None
                current.failure_count = 0
                current.next_attempt_at = next_attempt
                current.last_prune_error = prune_error
                current.last_archive_id = uploaded["id"]
                current.last_archive_name = uploaded["name"] or name
                current.last_archive_created_at = (
                    uploaded.get("created_time") or success_at
                )
                current.archive_count = archive_count
                current.running_started_at = None
                current.running_trigger = None

            _state.modify(self.store, succeed)
            logger.info("Google Drive T3 usage backup completed.")
        except Exception as exc:  # noqa: BLE001 - mapped to a fixed operator message
            message = _safe_error(exc)
            logger.warning(
                "Google Drive T3 usage backup failed (%s).", type(exc).__name__
            )
            failure_count = record.failure_count + 1
            next_attempt = self._retry_at(failure_count, self._now())

            def fail(current: DriveBackupRecord) -> None:
                current.last_error = message
                current.failure_count = failure_count
                current.next_attempt_at = next_attempt
                current.running_started_at = None
                current.running_trigger = None

            try:
                _state.modify(self.store, fail)
            except Exception:  # noqa: BLE001 - the original failure is already being reported
                logger.warning("Could not record the Google Drive backup failure.")
        finally:
            _state.release_run(self.store, trigger)


    def _prune(self, client: Any, folder_id: str) -> tuple[int | None, str | None]:
        try:
            archives = client.list_archives(folder_id)
        except Exception as exc:  # noqa: BLE001 - a prune warning must not fail a successful upload
            return None, _safe_error(exc)
        archives.sort(
            key=lambda item: (
                str(item.get("created_time") or ""),
                str(item.get("name") or ""),
            ),
            reverse=True,
        )
        kept = archives[:RETENTION]
        failures = 0
        for item in archives[RETENTION:]:
            try:
                client.delete_archive(folder_id, item["id"])
            except Exception:  # noqa: BLE001 - count the archive that remains in Drive
                failures += 1
        error = (
            f"Could not remove {failures} old backup{'s' if failures != 1 else ''}; they remain in Drive."
            if failures
            else None
        )
        return len(kept) + failures, error


    def tick(self, now: datetime | None = None) -> dict[str, Any] | None:
        moment = now or self._now()
        record = _state.read(self.store)
        if not record.connected or self._running(record):
            return None
        next_attempt = parse_iso(record.next_attempt_at)
        if next_attempt is not None and moment < next_attempt:
            return None
        if not self._due(record, moment):
            return None
        return self.run_backup("scheduled")

    @staticmethod
    def _due(record: DriveBackupRecord, now: datetime) -> bool:
        last_success = parse_iso(record.last_success_at)
        if last_success is None:
            return True
        today = now.astimezone(UTC).replace(
            hour=SCHEDULE_HOUR_UTC, minute=0, second=0, microsecond=0
        )
        cutoff = today if now >= today else today - timedelta(days=1)
        return last_success < cutoff


    def _next_daily(self, now: datetime) -> datetime:
        today = now.astimezone(UTC).replace(
            hour=SCHEDULE_HOUR_UTC, minute=0, second=0, microsecond=0
        )
        return today if now < today else today + timedelta(days=1)


    def _retry_at(self, failure_count: int, now: datetime) -> str | None:
        if failure_count >= MAX_BACKUP_ATTEMPTS:
            return self._iso(self._next_daily(now))
        seconds = RETRY_SECONDS[min(failure_count - 1, len(RETRY_SECONDS) - 1)]
        return self._iso(now + timedelta(seconds=seconds))

