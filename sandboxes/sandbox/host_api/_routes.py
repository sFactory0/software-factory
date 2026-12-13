"""Factory Backend route that mints one scoped direct-transfer grant."""

from __future__ import annotations

import os
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ._grants import (
    DEFAULT_GRANT_TTL_SECONDS,
    HostGrantError,
    direct_route_allowed,
    grant_secret,
    mint_grant,
)
from ._origin import resolve_host_api_public_url


class HostGrantRequest(BaseModel):
    method: str = Field(default="GET", max_length=10)
    path: str = Field(min_length=1, max_length=2048)
    ttl_seconds: int = Field(default=DEFAULT_GRANT_TTL_SECONDS, ge=1, le=300)


class HostGrantResponse(BaseModel):
    token: str
    expires_at: int
    origin: str


def create_router(management_permission: Callable[[Request], object] | None = None) -> APIRouter:
    router = APIRouter(tags=["host-api"])

    if management_permission is None:
        from sandbox._auth import check_authentication as management_permission

    @router.post("/api/host-grants", response_model=HostGrantResponse)
    def post_grant(
        payload: HostGrantRequest,
        _: object = Depends(management_permission),
    ) -> HostGrantResponse:
        path = payload.path.strip()
        if not path.startswith("/") or any(character in path for character in ("\r", "\n", "\0")):
            raise HTTPException(422, "The grant path must be one absolute Factory Backend path.")
        if not direct_route_allowed(payload.method, path):
            raise HTTPException(403, "This route is not a direct-transfer route.")
        try:
            token, expires_at = mint_grant(
                grant_secret(os.environ), payload.method, path, ttl_seconds=payload.ttl_seconds,
            )
        except HostGrantError as exc:
            raise HTTPException(503, str(exc)) from None
        origin = resolve_host_api_public_url()
        if origin is None:
            raise HTTPException(
                503,
                "The Factory Host API origin is not configured. Set APPS_BASE_DOMAIN or FACTORY_HOST_API_ORIGIN.",
            )
        return HostGrantResponse(token=token, expires_at=expires_at, origin=origin)

    return router
