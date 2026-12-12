"""In-process control for one active tracked OpenShell launch (ADR 0197)."""

from __future__ import annotations

import threading


class LaunchControl:
    """The stop signal and current device command for one launch."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stream = None
        self.cancelled = threading.Event()

    def attach(self, stream) -> None:
        with self._lock:
            self._stream = stream
        if self.cancelled.is_set() and stream is not None:
            stream.terminate()

    def detach(self, stream) -> None:
        with self._lock:
            if self._stream is stream:
                self._stream = None

    def cancel(self) -> None:
        self.cancelled.set()
        with self._lock:
            stream = self._stream
        if stream is not None:
            stream.terminate()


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
