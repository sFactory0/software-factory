"""Authenticated by the parent router; requests dispatch durable background runs."""

from typing import Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool

from ._models import QuotaState, Run, utc_now

quota_router = APIRouter(prefix="/api/quotas", tags=["quotas"])
_dispatch: Callable | None = None


def set_refresh_dispatcher(dispatch: Callable) -> None:
    global _dispatch
    _dispatch = dispatch


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


class RefreshPayload(BaseModel):
    source: Literal["cron", "manual", "check"] = "manual"


class SettingsPayload(BaseModel):
    enabled: StrictBool


@quota_router.get("", response_model=QuotaState)
def quota_status():
    return _store().get_quota_state()


@quota_router.post("/settings", response_model=QuotaState)
def quota_settings(payload: SettingsPayload):
    return _store().set_quota_enabled(payload.enabled)


@quota_router.post("/refresh", status_code=202, response_model=Run)
def quota_refresh(payload: RefreshPayload):
    if _dispatch is None:
        raise HTTPException(503, "Quota refresher worker is not configured")
    store = _store()
    run = store.claim_quota_run(payload.source)
    if run is None:
        raise HTTPException(409, "A quota check or refresher run is already in progress")
    try:
        _dispatch(run)
    except Exception:
        run.status, run.finished_at = "error", utc_now()
        run.error = "Quota refresher worker could not be dispatched"
        store.finish_quota_run(run)
        raise HTTPException(503, run.error) from None
    return run
