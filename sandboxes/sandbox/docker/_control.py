"""In-process control for one active tracked Docker Cloud launch (ADR 0210)."""

from __future__ import annotations

import threading


class LaunchControl:
    """The stop signal for one launch; Docker API calls are not long-lived streams."""

    def __init__(self) -> None:
        self.cancelled = threading.Event()

    def cancel(self) -> None:
        self.cancelled.set()


_LOCK = threading.RLock()
_CONTROLS: dict[str, LaunchControl] = {}


def register(launch_id: str) -> LaunchControl:
    control = LaunchControl()
    with _LOCK:
        _CONTROLS[launch_id] = control
    return control


def get(launch_id: str) -> LaunchControl | None:
    with _LOCK:
        return _CONTROLS.get(launch_id)


def cancel(launch_id: str) -> bool:
    control = get(launch_id)
    if control is None:
        return False
    control.cancel()
    return True


def unregister(launch_id: str) -> None:
    with _LOCK:
        _CONTROLS.pop(launch_id, None)
