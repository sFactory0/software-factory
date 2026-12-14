"""Cancel a tracked Docker Cloud launch and clean up anything it created (ADR 0210)."""

from __future__ import annotations

import threading
import time

from . import _control, _launch_store
from ._errors import DockerError

_CLEANING: dict[str, threading.Thread] = {}
_LOCK = threading.RLock()


class CancelError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409) -> None:
        self.status_code = status_code
        super().__init__(message)


def request(store, launch_id: str) -> _launch_store.DockerLaunchRecord:
    record = _launch_store.get(store, launch_id)
    if record is None:
        raise CancelError("This launch is no longer available.", 404)
    if record.status == "ready":
        raise CancelError("This launch already finished. Terminate the sandbox from the Sandboxes list instead.")
    if record.status in {"cancelled", "failed", "cleanup_pending"}:
        return record
    updated = _launch_store.update(
        store,
        launch_id,
        status="cancelling",
        phase="cancelling",
        label="Cancelling launch",
        error=None,
    ) or record
    _control.cancel(launch_id)
    with _LOCK:
        thread = _CLEANING.get(launch_id)
        if thread is None or not thread.is_alive():
            thread = threading.Thread(
                target=_finish,
                args=(store, launch_id),
                name=f"docker-cancel-{launch_id[:8]}",
                daemon=True,
            )
            _CLEANING[launch_id] = thread
            thread.start()
    return updated


def _finish(store, launch_id: str) -> None:
    """Wait for the worker to record the Docker handle, delete it, and settle the record."""
    try:
        record = _wait_for_handle(store, launch_id)
        if record is None:
            return
        from ._launch import _record_handle

        if not _record_handle(record):
            # No Docker resource exists yet, but a capability and Sign-in leases may have been issued.
            _release_launch_signins(store, record)
            _revoke_github(record)
            _launch_store.update(store, launch_id, status="cancelled", phase="cancelled", label="Cancelled")
            return
        try:
            _delete(store, record)
        except Exception as exc:  # noqa: BLE001
            detail = f"Cancellation requested, but cleanup is pending on Docker Cloud: {exc}"
            _launch_store.update(
                store,
                launch_id,
                status="cleanup_pending",
                phase="cleanup",
                label="Cleanup pending",
                error=_launch_store.redact(detail)[:1000],
            )
            return
        _launch_store.update(
            store,
            launch_id,
            status="cancelled",
            phase="cancelled",
            label="Cancelled",
            error=None,
        )
    finally:
        with _LOCK:
            _CLEANING.pop(launch_id, None)


def _wait_for_handle(store, launch_id: str) -> _launch_store.DockerLaunchRecord | None:
    from ._launch import _record_handle

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        record = _launch_store.get(store, launch_id)
        if record is None:
            return None
        if _record_handle(record) or _control.get(launch_id) is None:
            return record
        time.sleep(0.25)
    return _launch_store.get(store, launch_id)


def _revoke_github(record: _launch_store.DockerLaunchRecord) -> None:
    from ._launch import _record_handle, _revoke_access

    handle = _record_handle(record)
    _revoke_access(record.sandbox_id or (f"docker-{handle}" if handle else "docker-"))


def _release_launch_signins(store, record: _launch_store.DockerLaunchRecord) -> None:
    """Give back any Sign-in lease when a cancelled launch never produced a sandbox."""
    from . import _providers
    from ._launch import _reattach_signins

    _providers.release_host_signins(_reattach_signins(store, record, lambda _: None))


def _delete(store, record: _launch_store.DockerLaunchRecord) -> None:
    from . import _providers
    from ._launch import _client, _record_handle, _reattach_signins

    handle = _record_handle(record)
    if not handle:
        raise DockerError("The Docker sandbox handle is missing from its record.")
    client = _client()
    leases = _reattach_signins(store, record, lambda _: None)
    providers = {"saved": [], "held": []}
    if leases:
        try:
            providers = _providers.save_signins(client, handle, leases, release=False)
        except Exception:  # noqa: BLE001 - keep the reservation if the read failed
            _providers.hold_all(leases)
    try:
        client.delete_sandbox(handle)
    except Exception:
        _providers.hold_all(leases)
        raise
    finally:
        _revoke_github(record)
    _providers.release_saved(leases, providers["saved"], providers["held"])
