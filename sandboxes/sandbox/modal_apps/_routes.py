"""Basic-authenticated Modal Apps routes: saved reads, explicit refresh, and stop cleanup."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache

from ._service import (
    UNAVAILABLE_ERROR,
    ModalAppsError,
    ModalAppsService,
    default_service,
    validated_stop_args,
)

STOP_BODY_ERROR = "Send a JSON object with profile and app_ids."


def create_router(get_service: Callable[[], ModalAppsService] | None = None) -> APIRouter:
    def service() -> ModalAppsService:
        return get_service() if get_service is not None else default_service()

    def call(action: Callable[[], Any]) -> Any:
        try:
            return action()
        except ModalAppsError as exc:
            raise _fail(exc.status, str(exc)) from None
        except HTTPException:
            raise
        except Exception:
            raise _fail(503, UNAVAILABLE_ERROR) from None

    router = APIRouter(prefix="/api/modal-apps", tags=["Modal Apps"], dependencies=[Depends(_no_cache)])

    @router.get("")
    def list_modal_apps():
        """Return saved live-App snapshots per Profile. Never contacts Modal."""
        return call(lambda: service().view())

    @router.post("/refresh")
    def refresh_modal_apps():
        """Explicitly refresh each configured Profile once; a failed Profile keeps its saved snapshot."""
        return call(lambda: service().refresh())

    @router.post("/stop")
    async def stop_modal_apps(request: Request):
        """Stop selected Apps in one Profile and update its saved snapshot without another Modal listing."""
        try:
            body = await request.json()
        except Exception:
            raise _fail(422, STOP_BODY_ERROR) from None
        if not isinstance(body, dict):
            raise _fail(422, STOP_BODY_ERROR)
        try:
            profile, app_ids = validated_stop_args(body.get("profile"), body.get("app_ids"))
        except ModalAppsError as exc:
            raise _fail(exc.status, str(exc)) from None
        return await run_in_threadpool(call, lambda: service().stop(profile, app_ids))

    return router
