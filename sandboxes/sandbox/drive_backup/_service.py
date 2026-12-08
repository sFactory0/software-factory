"""The composed Google Drive backup and restore service (ADR 0172)."""

from __future__ import annotations

from ._backup import BackupMixin
from ._base import (
    CALLBACK_PATH,
    DASHBOARD_RETURN,
    MAX_ARCHIVE_BYTES,
    PREVIEW_TTL_SECONDS,
    RETENTION,
    BaseDriveBackup,
)
from ._connection import ConnectionMixin
from ._restore import RestoreMixin


class DriveBackupService(ConnectionMixin, BackupMixin, RestoreMixin, BaseDriveBackup):
    """One shared Drive connection, one scheduled backup, and one reviewed restore at a time."""


__all__ = [
    "CALLBACK_PATH",
    "DASHBOARD_RETURN",
    "MAX_ARCHIVE_BYTES",
    "PREVIEW_TTL_SECONDS",
    "RETENTION",
    "DriveBackupService",
]
