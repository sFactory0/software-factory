"""Which ``known_hosts`` file an SSH command to the Factory Host uses, and why it may be refused."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sandbox.config_store import ConfigStoreError

from . import _store
from ._errors import (
    HostKeyError,
    HostKeyNotPinned,
    HostKeyStoreUnreachable,
    mismatch_message,
    unpinned_for_host_message,
)
from ._known_hosts import known_hosts_path, lines_for, pinned_ports, read_local, write_local


class _Target(Protocol):
    host: str
    port: int


@dataclass(frozen=True)
class PinStatus:
    """Where the pin was found: ``local`` file, ``store``, ``unpinned``, or ``unreachable`` (store could not be read)."""

    state: str
    detail: str = ""


def _store_text(host: str, port: int) -> str | None:
    try:
        return _store.read_text(_store.open_store())
    except _store.StoreNotConfigured as exc:
        raise HostKeyStoreUnreachable(host, port, str(exc)) from None
    except ConfigStoreError as exc:
        raise HostKeyStoreUnreachable(host, port, f"the Central Config Store could not be read ({exc})") from None


def pin_status(host: str, port: int) -> PinStatus:
    """Read-only: where the pin for this host would come from. Never writes the local file."""
    local = read_local()
    if local is not None and lines_for(local, host, port):
        return PinStatus("local")
    try:
        text = _store_text(host, port)
    except HostKeyStoreUnreachable as exc:
        return PinStatus("unreachable", str(exc))
    if text is not None and lines_for(text, host, port):
        return PinStatus("store")
    return PinStatus("unpinned")


def ensure_known_hosts(config: _Target) -> Path:
    """The dedicated ``known_hosts`` for this host, filled from the store when the local file lacks it.

    A local pin is used as it is: a changed key is never refreshed from the store here (ssh refuses it, and the
    operator re-pins). Raises :class:`HostKeyError` before any connection when nothing is pinned or the store
    cannot be read.
    """
    host, port = config.host, int(config.port)
    path = known_hosts_path()
    local = read_local(path)
    if local is not None and lines_for(local, host, port):
        return path
    text = _store_text(host, port)
    if text is None or not lines_for(text, host, port):
        raise HostKeyNotPinned(host, port, pinned_ports(text or "", host))
    try:
        return write_local(text, path)
    except OSError as exc:
        raise HostKeyError(
            f"Cannot save the pinned SSH host key to {path} ({type(exc).__name__}); no SSH command was started."
        ) from None


def explain_ssh_failure(stderr: str, host: str, port: int) -> str | None:
    """A clear message when ssh's stderr says the host key was refused, else ``None``. Never refreshes the pin."""
    text = stderr or ""
    if "REMOTE HOST IDENTIFICATION HAS CHANGED" in text or "Offending" in text:
        return mismatch_message(host, port)
    if "host key is known for" in text or "Host key verification failed" in text:
        return unpinned_for_host_message(host, port)
    return None
