"""Short-lived, path- and method-scoped grants for direct host transfers.

A browser never receives the dashboard Basic-auth password. It asks the BFF for a
grant for one bulk route, then calls ``api.<domain>`` directly with that grant.
Grants are stateless HMAC tokens so every Factory Backend process can verify them
without a shared session store.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time

DEFAULT_GRANT_TTL_SECONDS = 120
MAX_GRANT_TTL_SECONDS = 300
_GRANT_TOKEN_PREFIX = "fhg1."
_GRANT_AUDIENCE = "factory-host-api"

# Only routes whose response or request is bulk bytes, a long-lived stream, or a
# video artifact may use a browser grant. Control responses keep Basic auth via the
# dashboard BFF. Machine clients keep their own scoped credentials.
_DIRECT_ROUTES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GET", re.compile(r"^/api/drive-backup/archives/[^/]+/download$")),
    ("POST", re.compile(r"^/api/drive-backup/restore/upload$")),
    ("GET", re.compile(r"^/api/testing/runs/[^/]+/artifacts/.+$")),
    ("GET", re.compile(r"^/api/(sandbox|docker|modal)-launches/[^/]+/(events|stream)$")),
    ("POST", re.compile(r"^/api/sandboxes/stream$")),
    ("GET", re.compile(r"^/api/t3-usage/bundle$")),
)


class HostGrantError(ValueError):
    """A grant request or token is invalid; messages never contain the token."""


def grant_secret(env: dict[str, str] | None = None) -> str:
    """The signing secret, or a password-derived key when the dedicated secret is unset."""
    values = env if env is not None else os.environ
    explicit = (values.get("FACTORY_HOST_GRANT_SECRET") or "").strip()
    if explicit:
        return explicit
    password = (values.get("WEB_UI_PASSWORD") or "").strip()
    if not password:
        raise HostGrantError("Host grants require WEB_UI_PASSWORD or FACTORY_HOST_GRANT_SECRET.")
    return hmac.new(
        password.encode("utf-8"), b"factory-host-grants-v1", hashlib.sha256,
    ).hexdigest()


def direct_route_allowed(method: str, path: str) -> bool:
    """Whether this method and path may be reached with a browser grant."""
    clean_method = method.strip().upper()
    clean_path = path.split("?", 1)[0]
    return any(
        clean_method == allowed_method and pattern.fullmatch(clean_path)
        for allowed_method, pattern in _DIRECT_ROUTES
    )


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _signature(secret: str, body: bytes) -> str:
    return _b64encode(hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest())


def mint_grant(
    secret: str,
    method: str,
    path: str,
    *,
    ttl_seconds: int = DEFAULT_GRANT_TTL_SECONDS,
    now: float | None = None,
) -> tuple[str, int]:
    """Mint one grant and return ``(token, expires_at_epoch_seconds)``."""
    clean_method = method.strip().upper()
    clean_path = path.split("?", 1)[0]
    if not direct_route_allowed(clean_method, clean_path):
        raise HostGrantError("This route is not a direct-transfer route.")
    ttl = max(1, min(int(ttl_seconds), MAX_GRANT_TTL_SECONDS))
    expires_at = int((now if now is not None else time.time()) + ttl)
    payload = {
        "aud": _GRANT_AUDIENCE,
        "exp": expires_at,
        "method": clean_method,
        "path": clean_path,
    }
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return f"{_GRANT_TOKEN_PREFIX}{_b64encode(body)}.{_signature(secret, body)}", expires_at


def verify_grant(
    secret: str,
    token: str,
    method: str,
    path: str,
    *,
    now: float | None = None,
) -> dict[str, object]:
    """Verify a grant for exactly this method and path, or raise ``HostGrantError``."""
    raw = (token or "").strip()
    if not raw.startswith(_GRANT_TOKEN_PREFIX):
        raise HostGrantError("Invalid host grant.")
    encoded = raw[len(_GRANT_TOKEN_PREFIX):]
    if encoded.count(".") != 1:
        raise HostGrantError("Invalid host grant.")
    body_b64, signature = encoded.split(".", 1)
    try:
        body = _b64decode(body_b64)
    except Exception:
        raise HostGrantError("Invalid host grant.") from None
    expected = _signature(secret, body)
    if not hmac.compare_digest(expected, signature):
        raise HostGrantError("Invalid host grant.")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HostGrantError("Invalid host grant.") from None
    if not isinstance(payload, dict):
        raise HostGrantError("Invalid host grant.")
    if payload.get("aud") != _GRANT_AUDIENCE:
        raise HostGrantError("Invalid host grant.")
    if int(payload.get("exp") or 0) <= int(now if now is not None else time.time()):
        raise HostGrantError("Host grant expired. Refresh the page and try again.")
    clean_method = method.strip().upper()
    clean_path = path.split("?", 1)[0]
    if payload.get("method") != clean_method or payload.get("path") != clean_path:
        raise HostGrantError("Host grant does not cover this route.")
    if not direct_route_allowed(clean_method, clean_path):
        raise HostGrantError("This route is not a direct-transfer route.")
    return payload
