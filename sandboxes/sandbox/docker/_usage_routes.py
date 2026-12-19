"""Basic-authenticated Docker Cloud usage routes: saved reads and explicit refresh."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ._usage import DockerUsageError

_NO_STORE = {"Cache-Control": "no-store"}


def create_router(get_usage):
    router = APIRouter(prefix="/api/docker-usage", tags=["Docker Cloud usage"])

    @router.get("")
    def snapshot():
        return get_usage().snapshot()

    @router.post("/refresh")
    def refresh():
        try:
            return get_usage().refresh()
        except DockerUsageError as exc:
            raise HTTPException(
                status_code=exc.status, detail=str(exc), headers=_NO_STORE
            ) from None

    return router
