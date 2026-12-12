"""Mint a scanned Tailscale device's enrollment Pairing URL over Tailscale SSH (ADR 0195)."""

from __future__ import annotations

import ipaddress
import re
import shlex
from urllib.parse import parse_qs, urlsplit

from ..host_config._errors import Rejected, Unavailable
from . import _host_access
from ._models import TrustedDeviceError
from ._tailscale_models import TailscalePeer

ENROLLMENT_TTL = "24h"
ENROLLMENT_LABEL = "Factory Enrollment"
MISSING_T3 = "__SF_T3_MISSING__"
MISSING_SSH = "__SF_SSH_MISSING__"
TAILSCALE_RANGE = ipaddress.IPv4Network("100.64.0.0/10")
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,63}$")
_PAIRING_URL = re.compile(r"^Pairing URL:\s*(\S+)\s*$", re.MULTILINE)
_APP_LINK = re.compile(r"^App link:\s*(t3code://\S+)\s*$", re.MULTILINE)
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{4,256}$")
_SECRET = re.compile(r"(?:pair#token=|token=)[A-Za-z0-9_-]+")


def username(value: str | None, peer: TailscalePeer) -> str:
    """The operating-system user that runs T3 Code on the device."""
    raw = (value or "").strip()
    if not raw:
        raw = (peer.user or "").split("@", 1)[0].strip()
    if not _USER.match(raw):
        raise TrustedDeviceError(
            "Enter the operating-system user that runs T3 Code on the device, using letters, digits, dots, "
            "hyphens, or underscores.",
            422,
            "ssh",
        )
    return raw


def target_host(peer: TailscalePeer) -> str:
    """Prefer the peer's Tailscale IPv4 address so the command does not depend on MagicDNS."""
    try:
        return _tailnet_ipv4(peer)
    except TrustedDeviceError:
        if peer.dns_name:
            return peer.dns_name.strip().rstrip(".")
        raise


def pairing_command(user: str, host: str) -> str:
    """The Factory Host command: Tailscale SSH to the device, then mint a 24-hour Pairing URL."""
    remote = (
        'T3_BIN="$(command -v t3 2>/dev/null || true)"; '
        'if [ -z "$T3_BIN" ]; then '
        'for candidate in "$HOME/.local/bin/t3" "$HOME/bin/t3" /usr/local/bin/t3 /opt/t3/t3; do '
        'if [ -x "$candidate" ]; then T3_BIN="$candidate"; break; fi; done; fi; '
        f'if [ -z "$T3_BIN" ]; then printf \'%s%s\\n\' \'__SF_T3_\' \'MISSING__\'; exit 0; fi; '
        'exec "$T3_BIN" pair --base-dir "${T3CODE_HOME:-$HOME/.t3}" '
        f"--ttl {ENROLLMENT_TTL} --label {shlex.quote(ENROLLMENT_LABEL)}"
    )
    return (
        "command -v ssh >/dev/null 2>&1 || "
        f"{{ printf '%s\\n' '{MISSING_SSH}'; exit 0; }}; "
        "ssh -T -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 "
        "-o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o LogLevel=ERROR "
        f"{shlex.quote(user + '@' + host)} {shlex.quote(remote)}"
    )


def create_pairing_url(peer: TailscalePeer, user: str) -> str:
    """Run the pairing command on the device and return the URL Factory will consume once."""
    host = target_host(peer)
    try:
        output = _host_access.run(pairing_command(user, host), timeout=120)
    except (Rejected, Unavailable) as exc:
        raise TrustedDeviceError(_ssh_message(str(exc)), 502, "ssh") from None
    if MISSING_SSH in output:
        raise TrustedDeviceError(
            "The Factory Host has no SSH client, so it cannot start Tailscale SSH. Install OpenSSH on the "
            "Factory Host and retry.",
            502,
            "ssh",
        )
    if MISSING_T3 in output:
        raise TrustedDeviceError(
            "T3 Code's `t3` command is not available as this user on the device. Install the T3 CLI for that "
            "user, then Connect again.",
            422,
            "unsupported",
        )
    return parse_pairing_url(output, peer)


def parse_pairing_url(output: str, peer: TailscalePeer) -> str:
    """Read T3's Pairing URL and move it to the peer's verified Tailscale IPv4 address."""
    raw = _printed_url(output)
    if not raw:
        raise TrustedDeviceError(
            "T3 Code did not return a Pairing URL. Check that T3 Code is running on the device.",
            502,
            "protocol",
        )
    try:
        parts = urlsplit(raw)
        hostname = (parts.hostname or "").strip().rstrip(".")
        port = parts.port
    except ValueError:
        raise TrustedDeviceError("T3 Code returned an unusable Pairing URL.", 502, "protocol") from None
    if parts.scheme != "http" or parts.username or parts.password or not hostname:
        raise TrustedDeviceError(
            "T3 Code did not report a plain HTTP Pairing URL. On the device, allow LAN and tailnet connections "
            "with `t3 up --lan` (or `t3 serve --lan`), then Connect again.",
            422,
            "unsupported",
        )
    if hostname.casefold() in _LOOPBACK:
        raise TrustedDeviceError(
            "T3 Code is not accepting tailnet connections. On the device, run `t3 up --lan` (or start "
            "`t3 serve --lan`), then Connect again.",
            422,
            "unsupported",
        )
    token = _token(parts) or _token_line(output)
    if not token or not _TOKEN.match(token):
        raise TrustedDeviceError("T3 Code returned a Pairing URL without a usable token.", 502, "protocol")
    if port is None:
        port = 80
    if not 1 <= port <= 65535:
        raise TrustedDeviceError("T3 Code returned a Pairing URL with an unusable port.", 502, "protocol")
    return f"http://{_tailnet_ipv4(peer)}:{port}/pair#token={token}"


def _printed_url(output: str) -> str:
    match = _PAIRING_URL.search(output)
    if match:
        return match.group(1).strip()
    app = _APP_LINK.search(output)
    if app:
        hosted = (parse_qs(urlsplit(app.group(1)).query).get("pairingUrl") or [""])[0].strip()
        return hosted
    return ""


def _token(parts) -> str:
    for value in (parts.fragment, parts.query):
        token = (parse_qs(value.lstrip("#")).get("token") or [""])[0].strip()
        if token:
            return token
    return ""


def _token_line(output: str) -> str:
    match = re.search(r"^Token:\s*([A-Za-z0-9_-]{4,256})\s*$", output, re.MULTILINE)
    return match.group(1) if match else ""


def _tailnet_ipv4(peer: TailscalePeer) -> str:
    for address in peer.addresses:
        try:
            if ipaddress.IPv4Address(address) in TAILSCALE_RANGE:
                return address
        except ValueError:
            continue
    raise TrustedDeviceError(
        "Tailscale did not report a Tailscale IPv4 address for this device. Scan the tailnet again and retry.",
        409,
        "tailscale",
    )


def _ssh_message(detail: str) -> str:
    text = _SECRET.sub("token=…", detail or "").strip()
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if re.search(r"permission denied|publickey|not permitted", first, re.IGNORECASE):
        return (
            "Tailscale SSH refused the Factory Host. Tag the device `tag:trusted-device`, enable Tailscale SSH "
            "(`sudo tailscale set --ssh`), and allow this Factory Host to connect as the T3 user."
        )
    if re.search(r"host key verification|remote host identification", first, re.IGNORECASE):
        return "The Factory Host does not trust the device's SSH host key. Check Tailscale on the device and retry."
    if re.search(r"timed out|no route|connection refused|unreachable", first, re.IGNORECASE):
        return (
            "The Factory Host could not reach the device over Tailscale. Bring the device online, check the "
            "tailnet policy, and retry."
        )
    return (
        f"Tailscale SSH could not start T3 Code's pairing on the device: {first[:300]}"
        if first
        else "Tailscale SSH could not start T3 Code's pairing on the device."
    )
