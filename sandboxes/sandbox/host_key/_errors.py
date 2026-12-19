"""Errors that stop a Factory Host SSH command before or after it connects, each with its own message."""

from __future__ import annotations

PIN_COMMAND = "modal-sandbox host pin"


class HostKeyError(RuntimeError):
    """Base: the Factory Host's SSH key cannot be trusted right now. The message says what to do."""


class HostKeyNotPinned(HostKeyError):
    """No host key is pinned for this host and port, neither in the local file nor in the Factory Config Store."""

    def __init__(self, host: str, port: int, other_ports: list[int] | None = None):
        elsewhere = (
            f" A key is pinned for {host} on port {', '.join(map(str, other_ports))}, not on port {port}; "
            "a pin is per host and port."
            if other_ports else ""
        )
        super().__init__(
            f"The SSH host key of the Factory Host ({host}:{port}) is not pinned (checked host {host}, port {port}), "
            f"so no SSH command was started.{elsewhere} "
            f"This machine does not accept an unverified host key. Check the fingerprint, then pin the key once: {PIN_COMMAND}"
        )


class HostKeyStoreUnreachable(HostKeyError):
    """The pin could not be read because the Factory Config Store could not be reached or is not configured."""

    def __init__(self, host: str, port: int, reason: str):
        super().__init__(
            f"Cannot tell whether the SSH host key of the Factory Host ({host}:{port}) is pinned: {reason}. "
            "No SSH command was started. Fix the Factory Host access (MODAL_SANDBOX_ENDPOINT_URL or APPS_BASE_DOMAIN, "
            "WEB_UI_USERNAME and WEB_UI_PASSWORD), "
            f"then run the command again; if the key was never pinned, pin it with: {PIN_COMMAND}"
        )


def mismatch_message(host: str, port: int) -> str:
    return (
        f"The SSH host key of the Factory Host ({host}:{port}) changed: it does not match the pinned key. "
        "This can mean the host was rebuilt, or that someone is intercepting the connection. "
        "The pin was not refreshed and nothing was accepted. Check the new fingerprint another way "
        f"(for example in the provider console or on the host itself), then re-pin: {PIN_COMMAND}"
    )


def unpinned_for_host_message(host: str, port: int) -> str:
    return (
        f"ssh found no pinned host key for the Factory Host ({host}:{port}) in the known_hosts file. "
        f"Check the fingerprint, then pin the key once: {PIN_COMMAND}"
    )
