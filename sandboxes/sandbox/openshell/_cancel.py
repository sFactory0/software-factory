"""Cancel a tracked OpenShell launch and clean up anything it created (ADR 0205)."""

from __future__ import annotations

import threading
import time

from sandbox.trusted_devices._models import TrustedDeviceError

from . import _control, _launch_store
from ._launch_store import OpenShellLaunchRecord

_CLEANING: dict[str, threading.Thread] = {}
_LOCK = threading.RLock()


class CancelError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409) -> None:
        self.status_code = status_code
        super().__init__(message)


def request(store, launch_id: str) -> OpenShellLaunchRecord:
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
                name=f"openshell-cancel-{launch_id[:8]}",
                daemon=True,
            )
            _CLEANING[launch_id] = thread
            thread.start()
    return updated


def _finish(store, launch_id: str) -> None:
    """Wait for the worker to report its sandbox name, delete it, and settle the record."""
    try:
        record = _wait_for_name(store, launch_id)
        if record is None:
            return
        if not record.sandbox_name:
            # No device name was reported, but a capability and Sign-in leases may still have been issued.
            _release_launch_signins(store, record)
            _revoke_github(record)
            _launch_store.update(store, launch_id, status="cancelled", phase="cancelled", label="Cancelled")
            return
        try:
            _delete(store, record)
        except Exception as exc:  # noqa: BLE001
            detail = f"Cancellation requested, but cleanup is pending on the device: {exc}"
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


def _wait_for_name(store, launch_id: str) -> OpenShellLaunchRecord | None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        record = _launch_store.get(store, launch_id)
        if record is None:
            return None
        if record.sandbox_name or _control.get(launch_id) is None:
            return record
        time.sleep(0.25)
    return _launch_store.get(store, launch_id)


def _revoke_github(record: OpenShellLaunchRecord) -> None:
    from ._launch import _revoke_access

    _revoke_access(record.sandbox_id or f"openshell-{record.device_id}-{record.sandbox_name or ''}")


def _release_launch_signins(store, record: OpenShellLaunchRecord) -> None:
    """Give back any Sign-in lease when a cancelled launch never produced a sandbox name."""
    from . import _providers
    from ._launch import _reattach_signins

    _providers.release_host_signins(_reattach_signins(store, record, lambda _: None))


def _delete(store, record: OpenShellLaunchRecord) -> None:
    from . import _providers
    from ._launch import _device, _reattach_signins, cleanup

    device = _device(store, record.device_id, require_ready=False)
    leases = _reattach_signins(store, record, lambda _: None)
    providers = {"saved": [], "held": []}
    if leases:
        try:
            providers = _providers.save_signins(
                device, record.sandbox_name or "", leases, release=False
            )
        except Exception:  # noqa: BLE001 - keep the reservation if the read failed
            _providers.hold_all(leases)
    try:
        output = cleanup(device, record.sandbox_name or "", record.device_port)
    except Exception:
        _providers.hold_all(leases)
        raise
    finally:
        _revoke_github(record)
    if "error" in output.casefold() and record.sandbox_name and record.sandbox_name in output:
        _providers.hold_all(leases)
        raise TrustedDeviceError(output.strip()[-300:] or "OpenShell did not confirm deletion.")
    _providers.release_saved(leases, providers["saved"], providers["held"])
