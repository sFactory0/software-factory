"""Read-only Docker Cloud billing through the Sandboxes console's Connect API.

The public Sandboxes REST API has no usage operation. Docker's Sandboxes console
reads its Usage & billing page through ``platform.v1.BillingService`` at
``https://sandboxes.docker.com/api`` with the Docker access token the Factory Host
already holds. This adapter keeps that wire shape in one place and returns only
the fixed-shape summary the Dashboard shows, keeping every reported credit
balance. No state is persisted here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
import json
import math
import urllib.error
import urllib.request
from typing import Any

from ._errors import DockerAuthError

BASE_URL = "https://sandboxes.docker.com/api"
BILLING_METHOD = "/platform.v1.BillingService/GetBillingSummary"
_TIMEOUT_SECONDS = 30
_UNREACHABLE = "Docker Cloud billing could not be reached. Try Refresh."

BillingTransport = Callable[[str, Mapping[str, str], bytes], tuple[int, bytes]]


class BillingError(RuntimeError):
    """A billing read failed with a safe, user-facing message."""


def post_json(
    url: str, headers: Mapping[str, str], body: bytes
) -> tuple[int, bytes]:
    """POST one Connect JSON request and return its status and body."""
    request = urllib.request.Request(url, data=body, method="POST", headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        raise BillingError(_UNREACHABLE) from None


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _timestamp(value: Any) -> str | None:
    """Validate an ISO instant with an offset and normalize it to UTC."""
    cleaned = _text(value)
    if cleaned is None:
        return None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except (ValueError, OverflowError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _money(value: Any) -> float | None:
    parsed = _decimal(value)
    if parsed is None or parsed < 0:
        return None
    converted = float(parsed)
    if not math.isfinite(converted):
        return None
    return converted


def summarize_billing(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Turn Docker's Connect billing response into the fixed-shape summary the Dashboard shows."""
    bill = payload.get("nextBill")
    if not isinstance(bill, Mapping):
        bill = {}
    raw_balances = payload.get("credits")
    balances: list[dict[str, Any]] = []
    if isinstance(raw_balances, list):
        for item in raw_balances:
            if not isinstance(item, Mapping):
                continue
            balances.append(
                {
                    "balance_key": _text(item.get("balanceKey")),
                    "name": _text(item.get("name")),
                    "remaining": _money(item.get("remaining")),
                    "currency": _text(item.get("currency")),
                }
            )
    return {
        "currency": _text(bill.get("currency")),
        "recorded_usage": _money(bill.get("usageTotal")),
        "credits_applied": _money(bill.get("creditsApplied")),
        "period_start": _timestamp(bill.get("periodStart")),
        "period_end": _timestamp(bill.get("periodEnd")),
        "credit_balances": balances,
    }


class DockerBillingClient:
    """One read-only Docker billing request using the saved or refreshed access token."""

    def __init__(
        self,
        token: str | Callable[[], str],
        *,
        base_url: str = BASE_URL,
        transport: BillingTransport | None = None,
    ) -> None:
        self._token_source = token if callable(token) else (lambda: token)
        self.base_url = base_url.rstrip("/")
        self._transport = transport or post_json

    def _token(self) -> str:
        try:
            token = self._token_source()
        except DockerAuthError as exc:
            raise BillingError(str(exc)) from None
        except Exception:
            raise BillingError(
                "The Docker Connection could not be used. Sign in with Docker in Factory Settings > Connections."
            ) from None
        value = str(token or "").strip()
        if not value:
            raise BillingError(
                "The Docker Connection is missing. Sign in with Docker in Factory Settings > Connections."
            )
        return value

    def summary(self) -> dict[str, Any]:
        url = f"{self.base_url}{BILLING_METHOD}"
        headers = {
            "Authorization": f"Bearer {self._token()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
        }
        try:
            status, body = self._transport(url, headers, b"{}")
        except BillingError:
            raise
        except Exception:
            raise BillingError(_UNREACHABLE) from None
        if status in (401, 403):
            raise BillingError(
                "Docker refused billing access. Reconnect Docker in Factory Settings > Connections "
                "and confirm billing access."
            )
        if status in (404, 405):
            raise BillingError("Docker Cloud billing is not available for this account.")
        if status >= 400:
            raise BillingError("Docker Cloud billing is temporarily unavailable. Try Refresh.")
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, ValueError):
            raise BillingError("Docker Cloud returned unreadable billing data.") from None
        if not isinstance(payload, Mapping):
            raise BillingError("Docker Cloud returned unreadable billing data.")
        return summarize_billing(payload)
