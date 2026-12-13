"""Vercel FOCUS billing charges: bounded reads and a saved summary.

The REST endpoint returns JSONL, so it cannot use the dashboard's JSON transport.
The client exposes one raw GET seam for tests; reads are read-only and never change
billing settings.
"""

from __future__ import annotations

import json
from collections import defaultdict
from urllib.parse import urlencode
from datetime import UTC, datetime
from typing import Any, Callable

import httpx

API_BASE = "https://api.vercel.com"
_TIMEOUT_SECONDS = 30


class BillingError(RuntimeError):
    """A billing read failed with a safe message."""


RawGet = Callable[[str, dict[str, str]], tuple[int, str]]


def _raw_http_get(url: str, headers: dict[str, str]) -> tuple[int, str]:
    try:
        with httpx.Client(timeout=_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise BillingError(f"Vercel billing could not be reached ({type(exc).__name__}).") from None
    return response.status_code, response.text


def _month_bounds(now: datetime) -> tuple[str, str]:
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start.isoformat().replace("+00:00", "Z"), end.isoformat().replace("+00:00", "Z")


def parse_jsonl(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            rows.append(value)
    return rows


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _money(value: float) -> float:
    return round(value, 6)


def _category_total(rows: list[dict[str, Any]], category: str, field: str) -> float | None:
    values = [
        _number(row.get(field))
        for row in rows
        if str(row.get("ChargeCategory") or "").strip().lower() == category.lower()
    ]
    present = [value for value in values if value is not None]
    return _money(sum(present)) if present else None


def summarize(
    rows: list[dict[str, Any]],
    *,
    period_start: str,
    period_end: str,
    scope_label: str,
    commitments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A bounded summary of FOCUS rows; absent metrics stay ``None`` rather than zero."""
    categories = ("Usage", "Credit", "Purchase", "Adjustment", "Tax")
    billed = {category.lower(): _category_total(rows, category, "BilledCost") for category in categories}
    effective = {category.lower(): _category_total(rows, category, "EffectiveCost") for category in categories}
    currencies = sorted({str(row.get("BillingCurrency")) for row in rows if row.get("BillingCurrency")})
    daily: dict[str, dict[str, float]] = defaultdict(lambda: {"billed": 0.0, "effective": 0.0})
    services: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"billed": 0.0, "effective": 0.0, "quantity": 0.0, "unit": None}
    )
    for row in rows:
        if str(row.get("ChargeCategory") or "").strip().lower() != "usage":
            continue
        day = str(row.get("ChargePeriodStart") or "")[:10]
        billed_value = _number(row.get("BilledCost"))
        effective_value = _number(row.get("EffectiveCost"))
        if day:
            if billed_value is not None:
                daily[day]["billed"] += billed_value
            if effective_value is not None:
                daily[day]["effective"] += effective_value
        service = str(row.get("ServiceName") or "Other")
        bucket = services[service]
        if billed_value is not None:
            bucket["billed"] += billed_value
        if effective_value is not None:
            bucket["effective"] += effective_value
        quantity = _number(row.get("ConsumedQuantity"))
        if quantity is not None:
            bucket["quantity"] += quantity
        if row.get("ConsumedUnit") and bucket["unit"] is None:
            bucket["unit"] = str(row["ConsumedUnit"])

    commitment_rows = []
    for row in commitments or []:
        cost = _number(row.get("ContractCommitmentCost"))
        quantity = _number(row.get("ContractCommitmentQuantity"))
        commitment_rows.append({
            "category": row.get("ContractCommitmentCategory"),
            "type": row.get("ContractCommitmentType"),
            "cost": _money(cost) if cost is not None else None,
            "quantity": quantity,
            "unit": row.get("ContractCommitmentUnit"),
            "period_start": row.get("ContractCommitmentPeriodStart"),
            "period_end": row.get("ContractCommitmentPeriodEnd"),
            "description": row.get("ContractCommitmentDescription"),
        })

    return {
        "period_start": period_start,
        "period_end": period_end,
        "scope_label": scope_label,
        "currency": currencies[0] if len(currencies) == 1 else None,
        "available": bool(rows),
        "billed": billed,
        "effective": effective,
        "daily": [
            {"date": day, "billed": _money(values["billed"]), "effective": _money(values["effective"])}
            for day, values in sorted(daily.items())
        ],
        "services": [
            {
                "name": name,
                "billed": _money(values["billed"]),
                "effective": _money(values["effective"]),
                "quantity": values["quantity"] or None,
                "unit": values["unit"],
            }
            for name, values in sorted(services.items(), key=lambda item: item[1]["effective"], reverse=True)
        ],
        "commitments": commitment_rows,
    }


class VercelBillingClient:
    """One read-only Vercel billing client for the selected account or team."""

    def __init__(self, token: str, *, team_id: str | None = None, raw_get: RawGet | None = None,
                 base_url: str = API_BASE):
        self.token = token
        self.team_id = team_id
        self.raw_get = raw_get or _raw_http_get
        self.base_url = base_url.rstrip("/")

    def _url(self, path: str, params: dict[str, str]) -> str:
        query = dict(params)
        if self.team_id:
            query["teamId"] = self.team_id
        encoded = urlencode(query)
        return f"{self.base_url}{path}?{encoded}" if encoded else f"{self.base_url}{path}"

    def _get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        url = self._url(path, params)
        status, text = self.raw_get(url, {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/jsonl",
            "Accept-Encoding": "gzip",
        })
        if status == 401:
            raise BillingError("Vercel sign-in expired. Reconnect in Factory Settings.")
        if status == 403:
            raise BillingError("Vercel billing access was refused for this account or team.")
        if status >= 400:
            raise BillingError(f"Vercel billing returned HTTP {status}.")
        return parse_jsonl(text)

    def charges(self, period_start: str, period_end: str) -> list[dict[str, Any]]:
        return self._get("/v1/billing/charges", {"from": period_start, "to": period_end})

    def contract_commitments(self, period_start: str, period_end: str) -> list[dict[str, Any]]:
        """Enterprise commitments; an empty list is the normal non-Enterprise answer."""
        return self._get("/v1/billing/contract-commitments", {"from": period_start, "to": period_end})
