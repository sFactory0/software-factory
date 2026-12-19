"""OpenCode Go: usage-endpoint numbers and a paid-model dummy request, both through the saved OpenCode Sign-in."""

from contextlib import contextmanager
from datetime import datetime
import math

import httpx
from pydantic import ValidationError

from sandbox.opencode._usage import (
    KeyRejected, SubscriptionRequired, Unavailable, USAGE_URL, fetch_usage, plausible_key,
)

from ._models import QuotaError, QuotaNumbers, Window

# The blob name in the Sign-in store: the raw OpenCode Go API key text.
KEY_FILE = "key"
CHAT_URL = "https://opencode.ai/inference/go/openai/v1/chat/completions"
# A paid Go model: free models are refused outside OpenCode and do not start the allowance.
PING_MODEL = "mimo-v2.6-flash"
SESSION_ID = "factory-quota-refresher"  # OpenCode asks clients to send a stable session header.
PING_TIMEOUT = httpx.Timeout(60.0, connect=5.0)

REJECTED ="OpenCode rejected the API key. Check the OpenCode Sign-in in Settings → Providers."
NO_SUBSCRIPTION = "No active OpenCode Go subscription."
EXHAUSTED = "OpenCode reports the allowance is exhausted."
UNAVAILABLE = "OpenCode is unavailable."
UNEXPECTED = "OpenCode returned unexpected usage data"


def _window(item) -> Window:
    """`percent` is the share used, so a window with `rate-limited` status has nothing left whatever it says."""
    if not isinstance(item, dict):
        raise ValueError
    percent = item["percent"]
    if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not math.isfinite(percent) or not 0 <= percent <= 100:
        raise ValueError
    status = item.get("status", "ok")
    if status not in ("ok", "rate-limited"):
        raise ValueError
    reset = item.get("resetsAt")
    reset_at = None
    if reset is not None:
        if not isinstance(reset, str):
            raise ValueError
        reset_at = datetime.fromisoformat(reset.replace("Z", "+00:00"))
        if reset_at.tzinfo is None:
            raise ValueError
    return Window(remaining_pct=0 if status == "rate-limited" else round(100.0 - percent, 2), reset_at=reset_at)


def parse_numbers(body: dict) -> QuotaNumbers:
    """Rolling is the five-hour window; all three windows must be valid, since a missing one cannot be guarded."""
    try:
        usage = body["usage"]
        return QuotaNumbers(five_hour=_window(usage["rolling"]), weekly=_window(usage["weekly"]),
                            monthly=_window(usage["monthly"]))
    except (KeyError, TypeError, ValueError, OverflowError, ValidationError):
        raise QuotaError(UNEXPECTED) from None


def usage_body(key: str, *, transport: httpx.BaseTransport | None = None) -> dict:
    """The parsed usage answer. The key travels only in the Authorization header; errors never carry it or the body."""
    try:
        return fetch_usage(key, transport=transport)
    except KeyRejected:
        raise QuotaError(REJECTED) from None
    except SubscriptionRequired:
        raise QuotaError(NO_SUBSCRIPTION) from None
    except Unavailable:
        raise QuotaError(UNAVAILABLE) from None


class OpenCodeAccount:
    """One OpenCode Go API key. `transport` lets tests replace the network; errors never carry the key or a response body."""

    def __init__(self, key: str, *, transport: httpx.BaseTransport | None = None):
        self._key = key
        self._transport = transport

    def fetch_numbers(self) -> QuotaNumbers:
        return parse_numbers(usage_body(self._key, transport=self._transport))

    def ping(self) -> None:
        """One tiny non-streaming completion on a paid Go model, which starts the rolling window."""
        if not plausible_key(self._key):
            raise QuotaError(REJECTED)
        try:
            with httpx.Client(timeout=PING_TIMEOUT, transport=self._transport) as client:
                response = client.post(CHAT_URL, headers={
                    "Authorization": f"Bearer {self._key}", "Content-Type": "application/json",
                    "x-opencode-session": SESSION_ID,
                }, json={"model": PING_MODEL, "stream": False, "max_tokens": 16,
                         "messages": [{"role": "user", "content": "Reply hi only."}]})
        except (httpx.HTTPError, OSError):
            raise QuotaError(UNAVAILABLE) from None
        status = response.status_code
        if response.is_success:
            return
        if status == 401:
            raise QuotaError(REJECTED)
        if status == 403:
            raise QuotaError(NO_SUBSCRIPTION)
        if status == 429:
            raise QuotaError(EXHAUSTED)
        if status >= 500:
            raise QuotaError(UNAVAILABLE)
        raise QuotaError(f"OpenCode did not accept the dummy request (HTTP {status}).")


@contextmanager
def open_lease(lease, read_back, *, transport: httpx.BaseTransport | None = None):
    """Yield an account over the leased key. A key does not rotate, so nothing is read back."""
    del read_back
    yield OpenCodeAccount(lease.files[KEY_FILE].decode("utf-8"), transport=transport)
