"""Scoped, short-lived grants for the bulk backup download (ADR 0199 decision 4, ADR 0200).

The Secrets Dashboard mints a grant with the operator login. The browser then downloads the backup
directly from the host with that grant, so the archive never passes through a Vercel function. A grant
is an HMAC over one method, one path and an expiry; it cannot reach any other route.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json

GRANT_TTL_SECONDS = 300
BACKUP_PATH = "/api/backup"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _signature(secret: bytes, body: str) -> str:
    return _b64(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())


def mint(secret: bytes, *, method: str, path: str, now: float) -> str:
    payload = {"m": method, "p": path, "e": int(now) + GRANT_TTL_SECONDS}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{body}.{_signature(secret, body)}"


def verify(secret: bytes, token: str, *, method: str, path: str, now: float) -> bool:
    body, separator, signature = token.partition(".")
    if not separator or not body or not signature:
        return False
    if not hmac.compare_digest(signature, _signature(secret, body)):
        return False
    try:
        payload = json.loads(_unb64(body).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    return (
        payload.get("m") == method
        and payload.get("p") == path
        and isinstance(payload.get("e"), int)
        and payload["e"] > now
    )
