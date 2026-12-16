"""Authenticated routes for saved Factory commit status and its explicit refresh."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ._service import CommitStatusNotConfigured, CommitStatusService


class CommitStatusRefreshBody(BaseModel):
    section: Literal["sandboxes", "snapshots"]
    revisions: list[str] = Field(default_factory=list, max_length=500)


def create_router(
    store_getter=None,
    *,
    repository: Callable[[], str | None] | None = None,
    token: Callable[[], str | None] | None = None,
    transport=None,
    clock: Callable[[], str] | None = None,
) -> APIRouter:
    def store():
        if callable(store_getter):
            return store_getter()
        if store_getter is not None:
            return store_getter
        from sandbox.apps._store import get_default_store
        from sandbox.provider_snapshots import ProviderSnapshotStore

        return ProviderSnapshotStore(get_default_store().database)

    def service() -> CommitStatusService:
        options: dict[str, Any] = {}
        if repository is not None:
            options["repository"] = repository
        if token is not None:
            options["token"] = token
        if transport is not None:
            options["transport"] = transport
        if clock is not None:
            options["clock"] = clock
        return CommitStatusService(store(), **options)

    router = APIRouter(tags=["factory-commit-status"])

    @router.get("/api/sandbox-commits")
    def saved_commit_status():
        """Return the saved per-section commit status. Never contacts GitHub."""
        return service().read_all()

    @router.post("/api/sandbox-commits/refresh")
    def refresh_commit_status(payload: CommitStatusRefreshBody):
        """Compare the section's distinct Factory creation commits with one Latest Main Commit."""
        try:
            return service().refresh(payload.section, payload.revisions)
        except CommitStatusNotConfigured as exc:
            raise HTTPException(503, str(exc)) from exc

    return router
