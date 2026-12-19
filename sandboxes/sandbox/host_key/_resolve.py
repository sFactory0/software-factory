"""Which ``known_hosts`` file an SSH command to the Factory Host uses, and why it may be refused."""

from __future__ import annotations

from dataclasses import dataclass
import os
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
from ._known_hosts import known_hosts_path, lines_for, merged_text, pinned_ports, read_local, write_local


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
        raise HostKeyStoreUnreachable(host, port, f"the Factory Config Store could not be read ({exc})") from None


def _configured_text(host: str, port: int) -> str | None:
    """A pin delivered with a launch or saved in the Dashboard connection, which outranks a stale local file."""
    from_env = os.environ.get("FACTORY_HOST_KNOWN_HOSTS", "")
    if from_env.strip() and lines_for(from_env, host, port):
        return from_env
    try:
        from sandbox.host_config import on_factory_host

        if not on_factory_host():
            return None
        from sandbox.host_config._factory_host import saved_pin_text

        text = saved_pin_text()
        if text and lines_for(text, host, port):
            return text
    except Exception:  # noqa: BLE001 - the saved connection is an optimization here, never a reason to fail a command
        return None
    return None


def pin_status(host: str, port: int) -> PinStatus:
    """Read-only: where the pin for this host would come from. Never writes the local file."""
    if _configured_text(host, port):
        return PinStatus("connection")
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
    """The dedicated ``known_hosts`` for this host, filled from the saved connection, the store, or the local file.

    A configured pin (the launch environment or the Dashboard connection) is authoritative: it replaces this host's
    lines, so activating a replacement in the Dashboard is a deliberate re-trust. Otherwise a local pin is used as it
    is: a changed key is never refreshed from the store here (ssh refuses it, and the operator re-pins).
    """
    host, port = config.host, int(config.port)
    path = known_hosts_path()
    configured = _configured_text(host, port)
    if configured:
        existing = read_local(path) or ""
        return write_local(merged_text(existing, host, port, lines_for(configured, host, port)), path)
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
