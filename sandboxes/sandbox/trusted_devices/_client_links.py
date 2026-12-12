"""Automatic Connect and Trusted Device T3Code links (ADR 0195)."""

from __future__ import annotations

import json
import re
import shlex
from urllib.parse import urlsplit

from . import _service, _state, _tailnet, _tailscale_connect, _tailscale_service
from ._models import DeviceRecord, TrustedDeviceError, now_iso

LINK_TTL = "24h"
LINK_LABEL = "Trusted Device Pairing"
LINK_BEGIN = "__SF_T3_LINK_BEGIN__"
LINK_END = "__SF_T3_LINK_END__"
MISSING_T3 = "__SF_T3_MISSING__"
_CREDENTIAL = re.compile(r"^[A-Za-z0-9_-]{4,256}$")
_SAFE_ORIGIN = re.compile(r"^https?://[A-Za-z0-9][A-Za-z0-9.:-]*$")


def connect(store, tailscale_device_id: str, user: str = "", *, client=None) -> dict:
    """Mint the scanned device's enrollment Pairing URL over Tailscale SSH, then run the existing probe."""
    with _service._lock(store, f"tailscale:{tailscale_device_id}"):
        peer = _tailscale_service.connectable_peer(store, tailscale_device_id)
        existing = _tailscale_service.linked_device(store, peer)
        if existing is not None:
            name = peer.hostname or (peer.dns_name or "").split(".")[0] or "This device"
            raise TrustedDeviceError(
                f"{name} is already connected as a Trusted Device. Test or remove it below instead.",
                409,
                "tailscale",
            )
        account = _tailscale_connect.username(user, peer)
        url = _tailscale_connect.create_pairing_url(peer, account)
        return _service.probe(store, url, tailscale_device_id=tailscale_device_id, client=client)


def t3_link(store, device_id: str, *, client=None) -> dict:
    """Mint a fresh single-use 24-hour Pairing URL for the operator's own T3 Code client."""
    with _service._lock(store, device_id):
        row = _service._record(_state.read(store), device_id)
        if row.access_state == "removing":
            raise TrustedDeviceError("This device is being removed. Retry removal before generating a T3Code link.", 409)
        if not row.identity or not row.session:
            raise TrustedDeviceError("Connect the device before generating a T3Code link.", 409)
        origin = _safe_origin(row.origin)
        tailnet = _tailnet.verified_origin(origin)
        try:
            result = (client or _service._client()).run(
                origin,
                row.identity,
                row.session,
                _link_command(origin),
                timeout=120,
                tailnet_origin=tailnet,
            )
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", "protocol")
            raise TrustedDeviceError(_remote_message(code), 503 if code == "offline" else 409, code) from None
        output = str(result.get("output") or "")
        session = result.get("session")
        if isinstance(session, dict) and session != row.session:
            _service._save(store, device_id, lambda target: _session_updated(target, session))
        return _entry(output, origin)


def _safe_origin(origin: str) -> str:
    value = origin.rstrip("/")
    if not _SAFE_ORIGIN.match(value):
        raise TrustedDeviceError("The device's T3 address is not usable. Connect the device again.", 409)
    return value


def _link_command(origin: str) -> str:
    label = shlex.quote(LINK_LABEL)
    base = shlex.quote(origin.rstrip("/"))
    return (
        'T3_BIN="$(command -v t3 2>/dev/null || true)"; '
        'if [ -z "$T3_BIN" ]; then '
        'for candidate in "$HOME/.local/bin/t3" "$HOME/bin/t3" /usr/local/bin/t3 /opt/t3/t3; do '
        'if [ -x "$candidate" ]; then T3_BIN="$candidate"; break; fi; done; fi; '
        f'if [ -z "$T3_BIN" ]; then printf \'%s%s\\n\' \'__SF_T3_\' \'MISSING__\'; exit 0; fi; '
        f"printf '%s%s\\n' '__SF_T3_LINK_' 'BEGIN__'; "
        f'"$T3_BIN" auth pairing create --base-dir "${{T3CODE_HOME:-$HOME/.t3}}" '
        f"--ttl {LINK_TTL} --label {label} --base-url {base} --json; "
        f"rc=$?; printf '\\n%s%s\\n' '__SF_T3_LINK_' 'END__'; exit $rc"
    )


def _entry(output: str, origin: str) -> dict:
    if MISSING_T3 in output:
        raise TrustedDeviceError(
            "T3 Code's `t3` command is not available as this user on the device. Install the T3 CLI for that "
            "user, then retry.",
            422,
            "unsupported",
        )
    start = output.find(LINK_BEGIN)
    end = output.find(LINK_END, start + 1) if start >= 0 else -1
    if start < 0 or end < 0:
        detail = _first_line(output)
        raise TrustedDeviceError(
            f"The device did not return a T3Code link. {detail}" if detail else "The device did not return a T3Code link.",
            502,
            "protocol",
        )
    blob = output[start + len(LINK_BEGIN):end].strip()
    first, last = blob.find("{"), blob.rfind("}")
    if 0 <= first < last:
        blob = blob[first:last + 1]
    try:
        created = json.loads(blob)
    except ValueError:
        raise TrustedDeviceError("T3 Code returned an unreadable pairing link.", 502, "protocol") from None
    if not isinstance(created, dict):
        raise TrustedDeviceError("T3 Code returned an unreadable pairing link.", 502, "protocol")
    credential = str(created.get("credential") or "").strip()
    if not _CREDENTIAL.match(credential):
        raise TrustedDeviceError("T3 Code did not return a pairing credential.", 502, "protocol")
    url = _link_url(created.get("pairUrl"), origin, credential)
    return {
        "id": str(created.get("id") or "").strip() or None,
        "url": url,
        "status": "active",
        "label": str(created.get("label") or LINK_LABEL).strip(),
        "created_at": now_iso(),
        "expires_at": str(created.get("expiresAt") or "").strip() or None,
    }


def _link_url(pair_url: object, origin: str, credential: str) -> str:
    fallback = f"{origin.rstrip('/')}/pair#token={credential}"
    if not isinstance(pair_url, str) or "#token=" not in pair_url:
        return fallback
    try:
        expected = urlsplit(origin)
        actual = urlsplit(pair_url.strip())
    except ValueError:
        return fallback
    if actual.scheme == expected.scheme and actual.netloc == expected.netloc:
        return pair_url.strip()
    return fallback


def _session_updated(target: DeviceRecord, session: dict) -> None:
    target.session = session


def _remote_message(code: str) -> str:
    return {
        "offline": "The device is offline. Bring it online and retry.",
        "unauthorized": "Factory's T3 access to this device expired. Remove the device and connect it again.",
        "approval_required": "Approve Factory in T3 Code's Sharing & access settings on the device, then connect again.",
        "unsupported": "This device's T3 Code version does not support creating a pairing link.",
        "protocol": "T3 could not create a pairing link on the device.",
    }.get(code, "T3 could not create a pairing link on the device.")


def _first_line(output: str) -> str:
    text = re.sub(r"(?:pair#token=|token=)[A-Za-z0-9_-]+", "token=…", output or "")
    line = next((item.strip() for item in text.splitlines() if item.strip()), "")
    return line[:300]
