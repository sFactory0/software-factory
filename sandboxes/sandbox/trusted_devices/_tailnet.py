"""Plain-HTTP device origins are accepted only over a verified Tailscale path (ADR 0186, amendment).

A device's T3 origin may use plain HTTP when its address is a Tailscale IPv4 address and the Factory
Host's kernel routes that address through the Tailscale interface. Tailscale's range is shared with
other networks, so the address alone is not enough. Every device action repeats this check, so a
broken tailnet refuses the action before the device is contacted.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import parse_qs, urlsplit

from ..host_config._errors import Rejected, Unavailable
from . import _host_access
from ._models import TrustedDeviceError

TAILSCALE_INTERFACE = "tailscale0"
TAILSCALE_RANGE = ipaddress.IPv4Network("100.64.0.0/10")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def pairing_origin(pairing_url: str) -> str | None:
    """The origin a Pairing URL names, following a hosted `host=` parameter as T3 Code does."""
    parts = urlsplit(pairing_url.strip())
    hosted = (parse_qs(parts.query).get("host") or [""])[0].strip()
    try:
        return _origin(urlsplit(hosted) if hosted else parts)
    except ValueError:
        return None


def _origin(parts) -> str | None:
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname or parts.username or parts.password:
        return None
    port = "" if parts.port in (None, _DEFAULT_PORTS[parts.scheme]) else f":{parts.port}"
    return f"{parts.scheme}://{parts.hostname}{port}"


def verified_origin(origin: str | None) -> str | None:
    """The origin to trust over plain HTTP, once the Factory Host confirms its Tailscale route; None for HTTPS."""
    if origin is None or not origin.startswith("http://"):
        return None
    address = _tailscale_address(origin)
    try:
        interface = _host_access.route_interface(address)
    except (Rejected, Unavailable):
        raise TrustedDeviceError(
            f"The Factory Host could not check its Tailscale route to {address}. "
            "Verify the Factory Host connection in Factory Settings, then try again.",
            503,
            "offline",
        ) from None
    if interface != TAILSCALE_INTERFACE:
        raise TrustedDeviceError(
            f"The Factory Host reaches {address} through {interface or 'no network route'}, not Tailscale. "
            "Check that Tailscale is running on the Factory Host and that the device is online in the same tailnet.",
            503,
            "offline",
        )
    return origin


def _tailscale_address(origin: str) -> str:
    host = urlsplit(origin).hostname or ""
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        address = None
    if address is None or address not in TAILSCALE_RANGE:
        raise TrustedDeviceError(
            "Plain HTTP is accepted only for a device's Tailscale IPv4 address (100.64.0.0/10). "
            "Use an HTTPS address, or the device's Tailscale IP address with http://.",
            422,
            "transport",
        )
    return str(address)
