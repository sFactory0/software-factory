"""The Factory Host's Tailscale sign-in, netmap scan, and Trusted Device link checks."""

from __future__ import annotations

import ipaddress
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..host_config import _factory_host
from ..host_config._errors import Rejected, Unavailable
from . import _state, _tailnet, _tailscale_host, _tailscale_state
from ._models import DeviceRecord, TrustedDeviceError, now_iso
from ._tailscale_models import TailscaleHost, TailscalePeer, TailscaleState

_HOSTNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_TAG = re.compile(r"^tag:[A-Za-z][A-Za-z0-9-]{0,62}$")
_DEVICE_ID = re.compile(r"^[A-Za-z0-9]{1,200}$")
_AUTH_KEY = re.compile(r"^tskey-[A-Za-z0-9_-]{6,500}$")
_STATUS_ORDER = {"connected": 0, "ready": 1, "offline": 2}


def _error(message: str, status_code: int = 409, code: str = "tailscale") -> TrustedDeviceError:
    return TrustedDeviceError(message, status_code, code)


def _hostname(value: Any) -> str:
    name = value.strip() if isinstance(value, str) and value.strip() else "software-factory"
    if not _HOSTNAME.match(name):
        raise _error("Use a Tailscale hostname with letters, digits, and hyphens.", 422)
    return name


def _tag(value: Any) -> str | None:
    name = value.strip() if isinstance(value, str) else ""
    if not name:
        return None
    if not _TAG.match(name):
        raise _error("Use a tailnet tag such as tag:factory-host, or leave it blank.", 422)
    return name


def view(store) -> dict[str, Any]:
    _tailscale_state.migrate(store)
    state = _tailscale_state.read(store)
    return {
        "host": state.host.model_dump(),
        "scanned_at": state.scanned_at,
    }


def _refresh_host(store) -> TailscaleState:
    previous = _tailscale_state.read(store).host
    try:
        host, peers = _tailscale_host.read_status()
    except (Rejected, Unavailable) as exc:
        host = TailscaleHost(
            installed=previous.installed,
            connected=False,
            error=str(exc),
            checked_at=now_iso(),
        )
        peers = []

    def store_host(state: TailscaleState) -> TailscaleState:
        state.host = host
        state.peers = peers
        return state

    return _tailscale_state.modify(store, store_host)


def check_host(store) -> dict[str, Any]:
    _refresh_host(store)
    return view(store)


def install_host(store) -> dict[str, Any]:
    if _factory_host.load() is None:
        raise _error("Save and verify the Factory Host connection before installing Tailscale.", 409)
    try:
        _tailscale_host.install()
    except (Rejected, Unavailable) as exc:
        raise _error(f"Tailscale installation failed: {_detail(exc)}", 502, "offline") from None
    _refresh_host(store)
    return view(store)


def login_host(store, hostname: Any = "", tag: Any = "") -> dict[str, Any]:
    """Start the Factory Host's browser sign-in; the auth URL is shown, never the node key."""
    if _factory_host.load() is None:
        raise _error("Save and verify the Factory Host connection before signing the Factory Host in.", 409)
    name = _hostname(hostname)
    tag_name = _tag(tag)
    current = _refresh_host(store).host
    if current.connected:
        return view(store)
    if not current.installed:
        raise _error("Install Tailscale on the Factory Host before signing in.", 409)
    try:
        host, peers = _tailscale_host.login(name, tag_name)
    except (Rejected, Unavailable) as exc:
        _refresh_host(store)
        raise _error(f"The Factory Host did not start Tailscale sign-in: {_detail(exc)}", 502, "offline") from None

    def store_host(state: TailscaleState) -> TailscaleState:
        state.host = host
        state.peers = peers
        return state

    state = _tailscale_state.modify(store, store_host)
    if state.host.connected or state.host.auth_url or state.host.backend_state == "NeedsMachineAuth":
        return view(store)
    raise _error(
        state.host.error or "Tailscale did not return a sign-in link. Check the Factory Host and try again.",
        502,
        "offline",
    )


def join_host(store, auth_key: Any, hostname: Any = "") -> dict[str, Any]:
    """Join with an auth key when an operator needs a tagged or automated enrollment."""
    if _factory_host.load() is None:
        raise _error("Save and verify the Factory Host connection before joining Tailscale.", 409)
    key = auth_key.strip() if isinstance(auth_key, str) else ""
    if not _AUTH_KEY.match(key):
        raise _error("Paste a Tailscale auth key that starts with tskey-.", 422)
    name = _hostname(hostname)
    current = _refresh_host(store).host
    if current.connected:
        return view(store)
    try:
        _tailscale_host.up(key, name)
    except (Rejected, Unavailable) as exc:
        _refresh_host(store)
        raise _error(f"The Factory Host did not join the tailnet: {_detail(exc)}", 502, "offline") from None
    host = _refresh_host(store).host
    if not host.connected:
        raise _error(host.error or "The Factory Host did not join the tailnet.", 502, "offline")
    return view(store)


def scan(store) -> dict[str, Any]:
    state = _refresh_host(store)
    if not state.host.connected:
        raise _error("Join the Factory Host to the tailnet before scanning devices.", 409)
    records = [row for row in _state.read(store).devices if row.access_state != "removed"]
    rows = [_host_row(state, records)]
    rows.extend(_scan_row(peer, state, records) for peer in state.peers)
    rows.sort(key=lambda row: (_STATUS_ORDER.get(row["status"], 9), row["name"].casefold()))

    def mark_scanned(value: TailscaleState) -> TailscaleState:
        value.scanned_at = now_iso()
        return value

    state = _tailscale_state.modify(store, mark_scanned)
    return {"host": state.host.model_dump(), "devices": rows, "scanned_at": state.scanned_at}


def _scan_row(peer: TailscalePeer, state: TailscaleState, records: list[DeviceRecord]) -> dict[str, Any]:
    name = peer.hostname or (peer.dns_name or "").split(".")[0] or "Tailscale device"
    record = _linked_record(records, peer.id, name, peer.dns_name, peer.addresses)
    status = "connected" if record is not None else "offline" if not peer.online or peer.expired else "ready"
    return {
        "id": peer.id,
        "node_id": peer.id,
        "name": name[:120],
        "hostname": name[:120],
        "dns_name": peer.dns_name,
        "os": peer.os,
        "addresses": list(peer.addresses),
        "tags": list(peer.tags),
        "user": peer.user,
        "last_seen": peer.last_seen,
        "expired": peer.expired,
        "key_expiry": peer.key_expiry,
        "online": peer.online,
        "route": "direct" if peer.direct else "relay" if peer.relay else "unknown",
        "relay": peer.relay,
        "is_factory_host": _is_factory_host(state.host, peer.id, peer.dns_name, peer.addresses),
        "trusted_device_id": record.id if record else None,
        "status": status,
    }


def _host_row(state: TailscaleState, records: list[DeviceRecord]) -> dict[str, Any]:
    host = state.host
    node_id = host.id or ""
    name = host.hostname or "Factory Host"
    record = _linked_record(records, node_id, name, host.dns_name, host.addresses) if node_id else None
    return {
        "id": node_id or host.dns_name or (host.addresses[0] if host.addresses else "factory-host"),
        "node_id": node_id or host.dns_name or "",
        "name": name[:120],
        "hostname": name[:120],
        "dns_name": host.dns_name,
        "os": host.os,
        "addresses": list(host.addresses),
        "tags": list(host.tags),
        "user": None,
        "last_seen": None,
        "expired": False,
        "key_expiry": host.key_expiry,
        "online": True,
        "route": "unknown",
        "relay": None,
        "is_factory_host": True,
        "trusted_device_id": record.id if record else None,
        "status": "connected" if record else "ready",
    }


def link_probe(store, pairing_url: str, device_id: str) -> dict[str, Any]:
    """Bind a scanned Tailscale device to the Pairing URL Factory is about to use, once."""
    linked = verify_pairing_device(store, device_id, pairing_url)
    records = [row for row in _state.read(store).devices if row.access_state != "removed"]
    existing = _linked_record(records, linked["device_id"], linked["name"], linked.get("dns_name"), linked["addresses"])
    if existing is not None:
        raise _error(f"{linked['name']} is already connected as a Trusted Device. Test or remove it below instead.", 409)
    return linked


def connectable_peer(store, device_id: str) -> TailscalePeer:
    """The scanned, online peer an automatic Connect may mint its enrollment Pairing URL for."""
    state = _refresh_host(store)
    return _visible_peer(state, device_id, online=True)


def linked_device(store, peer: TailscalePeer) -> DeviceRecord | None:
    """The Trusted Device already bound to a scanned peer, if any."""
    records = [row for row in _state.read(store).devices if row.access_state != "removed"]
    return _linked_record(records, peer.id, peer.hostname, peer.dns_name, peer.addresses)


def _visible_peer(state: TailscaleState, device_id: str, *, online: bool) -> TailscalePeer:
    if not state.host.connected:
        raise _error("Join the Factory Host to the tailnet before connecting a scanned device.", 409)
    if state.host.id and device_id == state.host.id:
        raise _error("This is the Factory Host. Choose the computer you want it to reach.", 422)
    if not _DEVICE_ID.match(device_id or ""):
        raise _error("Choose a Tailscale device to connect.", 422)
    peer = next((item for item in state.peers if item.id == device_id), None)
    if peer is None:
        raise _error(
            "That Tailscale device is not visible to the Factory Host. Bring it online and check that your "
            "tailnet policy lets the host see it, then scan again.",
            404,
        )
    plain = peer.hostname or (peer.dns_name or "").split(".")[0]
    if _is_factory_host(state.host, peer.id, peer.dns_name, peer.addresses):
        raise _error("This is the Factory Host. Choose the computer you want it to reach.", 422)
    if peer.expired:
        raise _error(
            f"Tailscale reports that {plain or device_id}'s key expired. Sign in on that device, then scan again.",
            422,
        )
    if online and not peer.online:
        raise _error(f"{plain or device_id} is offline. Bring it online, then retry.", 422)
    return peer


def verify_pairing_device(store, device_id: str, pairing_url: str) -> dict[str, Any]:
    """Prove a Pairing URL names the Factory Host's scanned device before contacting it."""
    state = _refresh_host(store)
    peer = _visible_peer(state, device_id, online=False)
    origin = _tailnet.pairing_origin(pairing_url)
    if origin is None:
        raise _error("Enter the Pairing URL shown by T3 Code on the device.", 422)
    hostname = urlsplit(origin).hostname or ""
    plain = peer.hostname or (peer.dns_name or "").split(".")[0]
    if not _names_device(hostname, peer.addresses, peer.dns_name, plain):
        expected = ", ".join(peer.addresses) or peer.dns_name or plain or "its Tailscale address"
        raise _error(
            f"The Pairing URL names {hostname}, but Tailscale device {plain or device_id} is {expected}. "
            "Open T3 Code on that device and copy its Pairing URL.",
            422,
        )
    return {
        "device_id": peer.id or device_id,
        "name": (plain or peer.dns_name or "Tailscale device")[:120],
        "addresses": list(peer.addresses),
        "dns_name": peer.dns_name,
    }


def check_connection(store, row: DeviceRecord) -> dict[str, Any] | None:
    """Measure the Factory Backend's own path to a linked device, separately from command access."""
    if not row.tailscale:
        return None
    state = _tailscale_state.read(store)
    origin = row.origin.rstrip("/")
    peer = _peer_for_origin(state.peers, origin)
    result: dict[str, Any] = {
        "reachable": False,
        "latency_ms": None,
        "route": "direct" if peer and peer.direct else "relay" if peer and peer.relay else "unknown",
        "relay": peer.relay if peer else None,
        "t3_version": None,
        "environment_id": None,
        "error": None,
        "checked_at": now_iso(),
    }
    if origin.startswith("http://"):
        try:
            _tailnet.verified_origin(origin)
        except TrustedDeviceError as exc:
            result["error"] = str(exc)
            return result
    started = time.monotonic()
    try:
        with httpx.Client(timeout=5.0, follow_redirects=False) as client:
            response = client.get(f"{origin}/.well-known/t3/environment")
        result["latency_ms"] = max(0, round((time.monotonic() - started) * 1000))
        result["reachable"] = response.status_code == 200
        if response.status_code == 200:
            body = response.json()
            if isinstance(body, dict):
                result["t3_version"] = _text(body.get("serverVersion"))
                result["environment_id"] = _text(body.get("environmentId"))
        else:
            result["error"] = f"T3 answered HTTP {response.status_code}."
    except (httpx.HTTPError, ValueError):
        result["error"] = "The Factory Backend could not reach this device over Tailscale."
    return result


def _linked_record(
    records: list[DeviceRecord], device_id: str, hostname: str, dns_name: str | None, addresses: list[str],
) -> DeviceRecord | None:
    names = {hostname.casefold(), (dns_name or "").casefold().rstrip(".")} - {""}
    for row in records:
        link = row.tailscale if isinstance(row.tailscale, dict) else {}
        if link.get("device_id") == device_id:
            return row
        if link and hostname and str(link.get("name") or "").casefold() == hostname.casefold():
            return row
        host = (urlsplit(row.origin).hostname or "").casefold().rstrip(".")
        if host and (host in {item.casefold() for item in addresses} or host in names):
            return row
    return None


def _names_device(hostname: str, addresses: list[str], dns_name: str | None, plain: str | None) -> bool:
    candidate = hostname.casefold().rstrip(".")
    expected = {item.casefold() for item in addresses}
    if dns_name:
        expected.add(dns_name.casefold().rstrip("."))
    if plain:
        expected.add(plain.casefold())
    if candidate in expected:
        return True
    try:
        normalized = str(ipaddress.ip_address(hostname))
    except ValueError:
        return False
    return any(_normalized_address(item) == normalized for item in addresses)


def _normalized_address(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def _peer_for_origin(peers: list[TailscalePeer], origin: str) -> TailscalePeer | None:
    host = (urlsplit(origin).hostname or "").casefold().rstrip(".")
    return next(
        (
            peer for peer in peers
            if host in {item.casefold() for item in peer.addresses}
            or host in {(peer.dns_name or "").casefold().rstrip("."), peer.hostname.casefold()}
        ),
        None,
    )


def _is_factory_host(host: TailscaleHost, node_id: str, dns_name: str | None, addresses: list[str]) -> bool:
    if not host.connected:
        return False
    if host.id and node_id and host.id == node_id:
        return True
    if host.dns_name and dns_name and host.dns_name.casefold() == dns_name.casefold().rstrip("."):
        return True
    return bool(set(host.addresses).intersection(addresses))


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()[:300]
    return text or None


def _detail(exc: Exception) -> str:
    text = str(exc).strip().splitlines()
    line = text[0] if text else "the command failed."
    line = re.sub(r"tskey-[A-Za-z0-9_-]+", "tskey-…", line)
    line = re.sub(r"https://login\.tailscale\.com/a/[A-Za-z0-9]+", "https://login.tailscale.com/a/…", line)
    return line[:300]
