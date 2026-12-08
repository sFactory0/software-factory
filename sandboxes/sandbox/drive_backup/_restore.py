"""Archive listing, validated previews, write hold, and confirmed replacement."""

from __future__ import annotations

import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any

from . import _state
from ._base import MAX_ARCHIVE_BYTES, PREVIEW_TTL_SECONDS, _RestorePreview
from ._google import FOLDER_NAME, DriveAuthError, DriveRejected
from ._state import DriveBackupRecord


class RestoreMixin:
    def list_archives(self) -> list[dict[str, Any]]:
        record = _state.read(self.store)
        if not record.connected:
            raise DriveAuthError("Google Drive is not connected.")
        with self._drive(record) as client:
            folder = client.ensure_folder(FOLDER_NAME)
            archives = client.list_archives(folder["id"])
        archives.sort(
            key=lambda item: (
                str(item.get("created_time") or ""),
                str(item.get("name") or ""),
            ),
            reverse=True,
        )

        def remember(current: DriveBackupRecord) -> None:
            current.archive_count = len(archives)

        try:
            _state.modify(self.store, remember)
        except Exception:  # noqa: BLE001 - a status-only write must not fail the archive list
            pass
        return archives


    def download_archive(self, file_id: str) -> tuple[str, bytes]:
        record = _state.read(self.store)
        if not record.connected or not record.folder_id:
            raise DriveAuthError("Google Drive is not connected.")
        with self._drive(record) as client:
            item, data = client.download_archive(record.folder_id, file_id)
        if len(data) > MAX_ARCHIVE_BYTES:
            raise DriveRejected("That backup archive is too large to download.")
        return str(item.get("name") or "usage-backup.tar.gz.age"), data

    def preview_from_drive(self, file_id: str, passphrase: str) -> dict[str, Any]:
        record = _state.read(self.store)
        if not record.connected or not record.folder_id:
            raise DriveAuthError("Google Drive is not connected.")
        with self._drive(record) as client:
            item, data = client.download_archive(record.folder_id, file_id)
        if len(data) > MAX_ARCHIVE_BYTES:
            raise DriveRejected("That backup archive is too large to restore.")
        path = self._write_preview_file(data)
        try:
            return self._stage_preview(
                path,
                str(item.get("name") or "Drive backup"),
                len(data),
                "drive",
                passphrase,
            )
        finally:
            path.unlink(missing_ok=True)


    def preview_upload(self, path: Path | str, name: str, passphrase: str) -> dict[str, Any]:
        source = Path(path)
        if source.stat().st_size > MAX_ARCHIVE_BYTES:
            raise DriveRejected("That backup archive is too large to restore.")
        try:
            return self._stage_preview(
                source, name, source.stat().st_size, "upload", passphrase
            )
        finally:
            source.unlink(missing_ok=True)


    def _stage_preview(
        self,
        path: Path,
        name: str,
        size: int,
        source: str,
        passphrase: str,
    ) -> dict[str, Any]:
        self.cleanup_expired_previews()
        with self._preview_lock:
            if self._previews:
                raise DriveRejected(
                    "A restore preview is already open. Confirm or cancel it first."
                )
        staged = self.usage.stage_archive(path, passphrase or None)
        try:
            hold = self.usage.begin_restore()
        except Exception:
            self.usage.discard_staged(staged)
            raise
        token = secrets.token_urlsafe(24)
        expires = self._now() + timedelta(seconds=PREVIEW_TTL_SECONDS)
        preview = _RestorePreview(
            token=token,
            staged=staged,
            hold=hold,
            passphrase=passphrase,
            name=name,
            size=size,
            source=source,
            summary=staged.summary,
            expires_at=expires,
        )
        with self._preview_lock:
            self._previews[token] = preview
        return {
            "token": token,
            "expires_at": self._iso(expires),
            "archive": {"name": name, "size": size, "source": source},
            "summary": staged.summary,
        }


    def confirm_restore(self, token: str) -> dict[str, Any]:
        preview = self._take_preview(token)
        try:
            self.usage.commit_staged(preview.staged, preview.hold)
        except Exception:
            self.usage.end_restore(preview.hold)
            self.usage.discard_staged(preview.staged)
            raise
        return {
            "restored": True,
            "archive": {
                "name": preview.name,
                "size": preview.size,
                "source": preview.source,
            },
            "summary": preview.summary,
        }


    def cancel_restore(self, token: str) -> None:
        preview = self._take_preview(token)
        self.usage.end_restore(preview.hold)
        self.usage.discard_staged(preview.staged)


    def cleanup_expired_previews(self) -> None:
        now = self._now()
        with self._preview_lock:
            expired = [
                token
                for token, item in self._previews.items()
                if item.expires_at <= now
            ]
        for token in expired:
            try:
                preview = self._take_preview(token)
            except DriveRejected:
                continue
            self.usage.end_restore(preview.hold)
            self.usage.discard_staged(preview.staged)


    def _take_preview(self, token: str) -> _RestorePreview:
        with self._preview_lock:
            preview = self._previews.pop(token, None)
        if preview is None:
            raise DriveRejected(
                "The restore preview expired or was already used. Preview the archive again."
            )
        if preview.expires_at <= self._now():
            self.usage.end_restore(preview.hold)
            self.usage.discard_staged(preview.staged)
            raise DriveRejected(
                "The restore preview expired. Preview the archive again."
            )
        return preview


    def _write_preview_file(self, data: bytes) -> Path:
        self.state_root.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".drive-restore-", dir=str(self.state_root))
        path = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            path.chmod(0o600)
            return path
        except Exception:
            path.unlink(missing_ok=True)
            raise


