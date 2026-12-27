"""Workspace-scoped Modal usage reported by the billing summary API.

Modal reports metered cost and adjustments for a billing cycle, but not the
remaining monthly credit balance or whether a payment method is verified. The
dashboard therefore shows recorded usage and applied credits, never an assumed
allowance. No state is persisted; the cache is only an error fallback.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Query
import modal
from pydantic import BaseModel, Field

from sandbox.profiles import (
    get_active_profile_name,
    get_client_for_profile,
    load_profiles_config,
)

billing_router = APIRouter(tags=["billing"])
_LOCK = threading.Lock()
_LAST_GOOD: dict[tuple[str, str], "WorkspaceBillingUsage"] = {}
_PROFILE_WORKSPACES: dict[str, tuple[Any, str]] = {}
_READ_ERROR = "Could not load Modal billing. Check billing access and try Refresh."


class WorkspaceBillingUsage(BaseModel):
    workspace_name: str | None = None
    profiles: list[str] = Field(default_factory=list)
    cycle_start: str
    cycle_end: str
    metered_cost_usd: float | None = None
    credits_applied_usd: float | None = None
    fetched_at: str | None = None
    stale: bool = False
    error: str | None = None


class BillingSummaryResponse(BaseModel):
    cycle_start: str
    cycle_end: str
    workspaces: list[WorkspaceBillingUsage] = Field(default_factory=list)


def _cycle(now: datetime) -> tuple[str, str]:
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start.isoformat(), end.isoformat()


def _decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _usage(
    summary: Any, start: str, end: str
) -> tuple[float | None, float | None, str | None]:
    if summary.start.isoformat() != start or summary.end.isoformat() != end:
        return None, None, "Modal returned a different billing period. Try Refresh."
    metered = _decimal(getattr(summary, "metered_cost", None))
    if metered is not None and metered < 0:
        metered = None
    adjustments = getattr(summary, "adjustments", None)
    # Only the Credits adjustment is shown; storage and network allowances are separate.
    raw_credits = adjustments.get("Credits") if isinstance(adjustments, dict) else None
    credits = _decimal(raw_credits)
    # Modal reports applied credits as a negative adjustment; a positive value is a grant, not usage.
    applied = -credits if credits is not None and credits <= 0 else None
    return (
        float(metered) if metered is not None else None,
        float(applied) if applied is not None else None,
        None,
    )


def _resolve(profile: str, named: bool = True) -> tuple[str, Any, str | None]:
    """Resolves one profile's workspace. An unnamed target (`named` false) is the default target: its label is for
    display, and the resolver keeps the environment client for it when no profile is configured (ADR 0045)."""
    client = None
    try:
        client = get_client_for_profile(profile if named else None)
        workspace = modal.Workspace.from_context(client=client)
        workspace.hydrate()
        name = workspace.name
        if not isinstance(name, str) or not name:
            raise ValueError("Workspace identity unavailable")
        with _LOCK:
            _PROFILE_WORKSPACES[profile] = (client, name)
        return name, workspace, None
    except Exception:
        # A name from different credentials must never select a cached balance.
        with _LOCK:
            previous = _PROFILE_WORKSPACES.get(profile)
        name = (
            previous[1]
            if previous is not None and previous[0] is client and client is not None
            else ""
        )
        return name, None, _READ_ERROR


def _fetch_workspace(
    name: str,
    candidates: list[tuple[str, Any, str | None]],
    start: str,
    end: str,
) -> WorkspaceBillingUsage:
    profiles = [profile for profile, _, _ in candidates]
    base = WorkspaceBillingUsage(
        workspace_name=name, profiles=profiles, cycle_start=start, cycle_end=end
    )
    key = (name, start)
    for _, workspace, _ in candidates:
        if workspace is None:
            continue
        try:
            summary = workspace.billing.summary(start[:7])
            metered, credits, error = _usage(summary, start, end)
            entry = base.model_copy(
                update={
                    "metered_cost_usd": metered,
                    "credits_applied_usd": credits,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "error": error,
                }
            )
            with _LOCK:
                if error is None:
                    _LAST_GOOD[key] = entry
                else:
                    _LAST_GOOD.pop(key, None)
            return entry
        except Exception:
            # Another profile for this workspace may have billing permission.
            continue
    with _LOCK:
        previous = _LAST_GOOD.get(key)
    if previous is not None:
        return previous.model_copy(
            update={"profiles": profiles, "stale": True, "error": _READ_ERROR}
        )
    return base.model_copy(update={"error": _READ_ERROR})


def get_billing_summary(profile: str | None = None) -> BillingSummaryResponse:
    """Read each distinct workspace once, trying alternate credentials on failure."""
    config = load_profiles_config()
    if profile and profile != "all" and profile not in config:
        raise HTTPException(status_code=400, detail="Unknown Modal Profile")
    if profile == "all":
        names, named = list(config), True
    else:
        names, named = [profile or get_active_profile_name() or "default"], bool(profile)
    if not names:
        names, named = [get_active_profile_name() or "default"], False
    start, end = _cycle(datetime.now(timezone.utc))
    with _LOCK:
        for key in list(_LAST_GOOD):
            if key[1] != start:
                del _LAST_GOOD[key]
    grouped: dict[str, list[tuple[str, Any, str | None]]] = {}
    unresolved = []
    with ThreadPoolExecutor(max_workers=min(6, len(names))) as executor:
        resolved = list(executor.map(_resolve, names, [named] * len(names)))
    for profile_name, (name, workspace, error) in zip(names, resolved):
        if not name:
            unresolved.append(
                WorkspaceBillingUsage(
                    profiles=[profile_name],
                    cycle_start=start,
                    cycle_end=end,
                    error=error,
                )
            )
        else:
            grouped.setdefault(name, []).append((profile_name, workspace, error))
    entries = []
    if grouped:
        with ThreadPoolExecutor(max_workers=min(6, len(grouped))) as executor:
            futures = [
                executor.submit(_fetch_workspace, name, candidates, start, end)
                for name, candidates in grouped.items()
            ]
            entries = [future.result() for future in futures]
    return BillingSummaryResponse(
        cycle_start=start, cycle_end=end, workspaces=entries + unresolved
    )


@billing_router.get("/api/billing/summary", response_model=BillingSummaryResponse)
def api_billing_summary(
    profile: str | None = Query(
        None, description="Modal Profile, or 'all' for distinct workspaces"
    ),
) -> BillingSummaryResponse:
    return get_billing_summary(profile)
