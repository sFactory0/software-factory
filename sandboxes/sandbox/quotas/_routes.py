"""Authenticated by the parent router; requests dispatch durable background runs."""

from typing import Callable, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, StrictBool

from ._models import QuotaPage, Run, utc_now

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


def _page(state, page=1):
    total = len(state.history)
    page = min(page, max(1, (total + 19) // 20))
    offset = (page - 1) * 20
    return QuotaPage(**state.model_dump(exclude={"history"}), history=state.history[offset:offset + 20],
                     history_page=page, history_total=total)


@quota_router.get("", response_model=QuotaPage)
def quota_status(page: int = Query(default=1, ge=1)):
    return _page(_store().get_quota_state(), page)


@quota_router.post("/settings", response_model=QuotaPage)
def quota_settings(payload: SettingsPayload):
    return _page(_store().set_quota_enabled(payload.enabled))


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
