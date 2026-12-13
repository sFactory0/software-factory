"""Tailscale SSH command transport for a Trusted Device (ADR 0205).

The Factory Backend does not need the device's T3 server to manage it. It SSHes to the
Factory Host over the saved connection, and the host SSHes to the device's Tailscale IPv4
address using Tailscale's identity-based policy. The device user is the operating-system
user reported by the T3 terminal probe, so the same account owns the T3 and OpenShell
commands.
"""

from __future__ import annotations

import ipaddress
import re
import shlex
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..host_config._errors import Rejected, Unavailable
from . import _host_access
from ._models import DeviceRecord, TrustedDeviceError
from ._tailscale_connect import MISSING_SSH, TAILSCALE_RANGE

_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,63}$")
_SECRET = re.compile(r"(?:pair#token=|token=)[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class SshTarget:
    user: str
    host: str


def target(device: DeviceRecord) -> SshTarget:
    """The device user and Tailscale IPv4 address used for command access."""
    user = str(device.device.get("user") or "").strip()
    if not _USER.match(user):
        raise TrustedDeviceError(
            "The device did not report the operating-system user that runs T3 Code. "
            "Connect the device again so Factory can record it.",
            409,
            "ssh",
        )
    return SshTarget(user=user, host=_host(device))


def available(device: DeviceRecord) -> bool:
    try:
        target(device)
    except TrustedDeviceError:
        return False
    return True


def command(device: DeviceRecord, remote: str) -> str:
    """The Factory Host command that runs `remote` on the device over Tailscale SSH."""
    destination = target(device)
    return (
        "command -v ssh >/dev/null 2>&1 || "
        f"{{ printf '%s\\n' '{MISSING_SSH}'; exit 0; }}; "
        "ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 "
        "-o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o LogLevel=ERROR "
        f"{shlex.quote(destination.user + '@' + destination.host)} {shlex.quote(remote)}"
    )


def run(device: DeviceRecord, remote: str, *, timeout: int = 120, stdin: str | None = None) -> str:
    """Run one command on the device and return its combined output.

    ``stdin`` travels through the Factory Host's SSH channel, so a credential file
    never appears in a process argument on the host or the device.
    """
    options = {"timeout": timeout}
    if stdin is not None:
        options["stdin"] = stdin
    try:
        output = _host_access.run(command(device, remote), **options)
    except (Rejected, Unavailable) as exc:
        raise TrustedDeviceError(_message(str(exc)), 502, "ssh") from None
    if MISSING_SSH in output:
        raise TrustedDeviceError(
            "The Factory Host has no SSH client, so it cannot use Tailscale SSH. Install OpenSSH on the "
            "Factory Host and retry.",
            502,
            "ssh",
        )
    return output


def stream(device: DeviceRecord, remote: str, *, timeout: int = 900) -> _host_access.HostStream:
    """Run one command on the device and return its live output stream."""
    try:
        return _host_access.open_stream(command(device, remote), timeout=timeout)
    except (Rejected, Unavailable) as exc:
        raise TrustedDeviceError(_message(str(exc)), 502, "ssh") from None


def _host(device: DeviceRecord) -> str:
    for address in device.tailscale.get("addresses") or []:
        try:
            if ipaddress.IPv4Address(str(address)) in TAILSCALE_RANGE:
                return str(address)
        except ValueError:
            continue
    origin = urlsplit(device.origin)
    try:
        address = ipaddress.IPv4Address(origin.hostname or "")
    except ValueError:
        address = None
    if address is not None and address in TAILSCALE_RANGE:
        return str(address)
    raise TrustedDeviceError(
        "The device's Tailscale IPv4 address is unknown. Connect the device through the Tailscale scan, or "
        "make its T3 address its Tailscale address, then retry.",
        409,
        "ssh",
    )


def _message(detail: str) -> str:
    text = _SECRET.sub("token=…", detail or "").strip()
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if re.search(r"permission denied|publickey|not permitted", first, re.IGNORECASE):
        return (
            "Tailscale SSH refused the Factory Host. Enable Tailscale SSH on the device (`sudo tailscale set "
            "--ssh`) and allow this Factory Host to connect as the T3 user."
        )
    if re.search(r"host key verification|remote host identification", first, re.IGNORECASE):
        return "The Factory Host does not trust the device's SSH host key. Check Tailscale on the device and retry."
    if re.search(r"connection refused", first, re.IGNORECASE):
        return (
            "Tailscale SSH is not accepting connections on the device. Run `sudo tailscale set --ssh` on the "
            "device, allow this Factory Host in the tailnet policy, then Test access again."
        )
    if re.search(r"timed out|no route|unreachable", first, re.IGNORECASE):
        return (
            "The Factory Host could not reach the device over Tailscale. Bring the device online, check the "
            "tailnet policy, and retry."
        )
    return (
        f"Tailscale SSH could not run the command on the device: {first[:300]}"
        if first
        else "Tailscale SSH could not run the command on the device."
    )
