"""Short-lived, one-time build-context tokens for a Trusted Device image build."""

from __future__ import annotations

import secrets
import threading
import time

_TTL_SECONDS = 15 * 60
_lock = threading.Lock()
_tokens: dict[str, tuple[bytes, float]] = {}


def issue(payload: bytes) -> str:
    token = secrets.token_urlsafe(32)
    with _lock:
        _prune()
        _tokens[token] = (payload, time.time() + _TTL_SECONDS)
    return token


def take(token: str) -> bytes | None:
    """Read a context once; a repeated read is refused so a leaked URL cannot rebuild later."""
    now = time.time()
    with _lock:
        _prune(now)
        entry = _tokens.pop(token, None)
        if entry is None or entry[1] < now:
            return None
        return entry[0]


def _prune(now: float | None = None) -> None:
    current = time.time() if now is None else now
    for token in [name for name, (_, expires) in _tokens.items() if expires < current]:
        _tokens.pop(token, None)
