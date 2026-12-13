"""The Trusted Device command transport: Tailscale SSH, with the T3 terminal as a fallback.

ADR 0205 makes Tailscale SSH the command path: it does not depend on the parent device's
T3 server, and it returns output while a command is still running. A device whose Tailscale
IPv4 address is not known still uses its saved T3 session until it is connected through the
Tailscale scan.
"""

from __future__ import annotations

from collections.abc import Iterator

from . import _ssh, _tailnet
from ._models import DeviceRecord, TrustedDeviceError


class StreamedCommand:
    """One device command whose output can be followed and whose process can be stopped."""

    def __init__(self, *, transport: str, stream=None, output: str | None = None) -> None:
        self.transport = transport
        self._stream = stream
        self._output = output
        self._code = 0

    def __iter__(self) -> Iterator[str]:
        if self._stream is not None:
            for line in self._stream:
                yield line
            self._code = self._stream.wait()
            return
        for line in (self._output or "").splitlines():
            yield line

    def wait(self) -> int:
        return self._code

    def terminate(self) -> None:
        if self._stream is not None:
            self._stream.terminate()

    def close(self) -> None:
        if self._stream is not None and hasattr(self._stream, "close"):
            self._stream.close()


def run(
    device: DeviceRecord,
    command: str,
    *,
    client=None,
    timeout: int = 120,
    stdin: str | None = None,
) -> dict:
    """Run one command on the device, preferring Tailscale SSH.

    A command that carries stdin (credential staging) requires the Tailscale SSH
    path; the T3 terminal transport does not carry a byte stream.
    """
    if client is None and _ssh.available(device):
        options = {"timeout": timeout}
        if stdin is not None:
            options["stdin"] = stdin
        return {"output": _ssh.run(device, command, **options), "session": None, "transport": "tailscale-ssh"}
    if stdin is not None:
        if client is None:
            raise TrustedDeviceError(
                "Credential staging requires Tailscale SSH on the Trusted Device. Connect the device through "
                "the Tailscale scan, then retry.",
                409,
                "ssh",
            )
        # An injected client owns its transport contract (the OpenShell tests use one that
        # accepts stdin); the production T3 terminal transport does not carry a byte stream.
        try:
            result = client.run(
                device.origin,
                device.identity,
                device.session,
                command,
                timeout=timeout,
                stdin=stdin,
            )
        except TypeError:
            raise TrustedDeviceError(
                "Credential staging requires Tailscale SSH on the Trusted Device. Connect the device through "
                "the Tailscale scan, then retry.",
                409,
                "ssh",
            ) from None
        return {**result, "transport": "t3"}
    tailnet = _tailnet.verified_origin(device.origin)
    try:
        from sandbox.t3_device_client import AccessClient

        result = (client or AccessClient()).run(
            device.origin,
            device.identity,
            device.session,
            command,
            timeout=timeout,
            tailnet_origin=tailnet,
        )
    except TrustedDeviceError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _remote_error(exc) from None
    return {**result, "transport": "t3"}


def stream(
    device: DeviceRecord,
    command: str,
    *,
    client=None,
    timeout: int = 900,
) -> StreamedCommand:
    """Run one command on the device, streaming its output when Tailscale SSH is available."""
    if client is None and _ssh.available(device):
        return StreamedCommand(transport="tailscale-ssh", stream=_ssh.stream(device, command, timeout=timeout))
    result = run(device, command, client=client, timeout=timeout)
    return StreamedCommand(transport=result.get("transport", "t3"), output=str(result.get("output") or ""))


def _remote_error(exc: Exception) -> TrustedDeviceError:
    code = getattr(exc, "code", None)
    messages = {
        "offline": "The device is offline. Bring it online and retry.",
        "unauthorized": "Factory's T3 access to this device expired. Remove the device and add it again with a new Pairing URL.",
        "approval_required": "Approve Factory in T3 Code's Sharing & access settings on the device, then create a new Pairing URL and connect again.",
        "unsupported": "This device does not support T3 terminal access. Update T3 Code on the device.",
        "protocol": "T3 could not complete the device operation.",
    }
    detail = str(exc).strip()
    message = messages.get(code, "The device operation failed.")
    if code not in messages and detail:
        message = detail[:500]
    return TrustedDeviceError(message, 503 if code == "offline" else 409, code)
