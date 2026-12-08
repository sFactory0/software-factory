"""In-process timer that wakes the Drive backup scheduler and lets durable state decide what is due."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from ._service import DriveBackupService

logger = logging.getLogger(__name__)

TICK_SECONDS = 60


def start_drive_backup_worker(
    store, *, service: DriveBackupService | None = None
) -> Callable[[], None]:
    """Start the daemon timer and return its stop function, which joins the thread."""
    worker_service = service or DriveBackupService(store)
    halted = threading.Event()

    def run() -> None:
        while not halted.is_set():
            try:
                worker_service.tick()
            except Exception as exc:  # noqa: BLE001 - the next tick retries
                # Log the type only: a Google or filesystem message could carry account detail.
                logger.warning(
                    "Google Drive backup tick failed (%s).", type(exc).__name__
                )
            if halted.wait(TICK_SECONDS):
                break

    thread = threading.Thread(target=run, name="drive-backup-timer", daemon=True)
    thread.start()

    def stop() -> None:
        halted.set()
        thread.join(timeout=30)

    return stop
