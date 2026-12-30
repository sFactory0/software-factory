"""Authenticated by the parent router; requests dispatch durable background runs."""

from datetime import datetime
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from ._dispatch import abandon_undispatched_run
from ._models import HISTORY_PAGE_SIZE, QuotaNotDue, QuotaPage, Run
from ._policy import QuotaPolicy

_dispatch: Callable | None = None


class _ReadableValidationRoute(APIRoute):
    """Report invalid input as one sentence in `detail`, which the dashboard shows to the person who typed it."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def readable(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                problems = []
                for error in exc.errors():
                    field = ".".join(str(part) for part in error["loc"] if part not in ("body", "query"))
                    message = error["msg"].removeprefix("Value error, ")
                    problems.append(f"{field}: {message}" if field else message)
                raise HTTPException(422, "; ".join(problems)) from None

        return readable


quota_router = APIRouter(prefix="/api/quotas", tags=["quotas"], route_class=_ReadableValidationRoute)


def set_refresh_dispatcher(dispatch: Callable) -> None:
    global _dispatch
    _dispatch = dispatch


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


class RefreshPayload(BaseModel):
    source: Literal["cron", "manual", "check"] = "manual"


class NotDue(BaseModel):
    skipped: Literal["not_due"] = "not_due"
    next_due_at: datetime | None = None


def _page(state, page=1):
    total = len(state.history)
    page = min(page, max(1, (total + HISTORY_PAGE_SIZE - 1) // HISTORY_PAGE_SIZE))
    offset = (page - 1) * HISTORY_PAGE_SIZE
    return QuotaPage(**state.model_dump(exclude={"history"}), history=state.history[offset:offset + HISTORY_PAGE_SIZE],
                     history_page=page, history_page_size=HISTORY_PAGE_SIZE, history_total=total,
                     next_scheduled_at=state.policy.next_scheduled_at(state.last_scheduled_at))


@quota_router.get("", response_model=QuotaPage)
def quota_status(page: int = Query(default=1, ge=1)):
    return _page(_store().get_quota_state(), page)


@quota_router.put("/policy", response_model=QuotaPage)
def quota_policy(policy: QuotaPolicy):
    return _page(_store().set_quota_policy(policy))


@quota_router.post("/refresh", status_code=202, response_model=Run,
                   responses={200: {"model": NotDue, "description": "A cron tick arrived before the Ping Interval elapsed; no run was created"}})
def quota_refresh(payload: RefreshPayload):
    if _dispatch is None:
        raise HTTPException(503, "Quota refresher worker is not configured")
    store = _store()
    try:
        run = store.claim_quota_run(payload.source, only_if_due=True)
    except QuotaNotDue as not_due:
        return JSONResponse(NotDue(next_due_at=not_due.next_due_at).model_dump(mode="json"))
    if run is None:
        raise HTTPException(409, "A quota check or refresher run is already in progress")
    try:
        _dispatch(run)
    except Exception:
        raise HTTPException(503, abandon_undispatched_run(store, run)) from None
    return run
