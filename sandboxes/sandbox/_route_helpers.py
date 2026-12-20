"""Small HTTP-boundary helpers shared by the authenticated dashboard routers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, Response

ErrorRule = tuple[
    type[Exception] | tuple[type[Exception], ...], int, Callable[[Exception], str] | str
]

NO_STORE = {"Cache-Control": "no-store"}
NO_STORE_PRAGMA = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def authorize_dashboard(
    request: Request,
    management_permission: Callable[[Request], object] | None,
    message: str = "Dashboard authentication required",
) -> None:
    """Reject an unauthenticated dashboard request before any service call."""
    if getattr(request.state, "sandbox_scope", None) is not None:
        raise HTTPException(403, message)
    if management_permission is None:
        raise HTTPException(403, message)
    # Existing auth dependencies raise HTTPException on failure.
    if management_permission(request) is False:
        raise HTTPException(403, message)


def invoke_route(fn: Callable[[], Any], rules: tuple[ErrorRule, ...]) -> Any:
    """Translate one service exception into its documented HTTP status."""
    try:
        return fn()
    except HTTPException:
        raise
    except Exception as exc:
        for error_types, status, message in rules:
            if isinstance(exc, error_types):
                detail = message(exc) if callable(message) else message
                raise HTTPException(status, detail) from None
        raise


def no_cache(response: Response) -> None:
    """Mark a dashboard response as uncached."""
    response.headers.update(NO_STORE)


def no_cache_with_pragma(response: Response) -> None:
    """Mark a legacy dashboard response as uncached, including Pragma: no-cache."""
    response.headers.update(NO_STORE_PRAGMA)


def fail(status: int, detail: str, **headers: str) -> HTTPException:
    """Build an HTTP error carrying the shared no-store headers."""
    return HTTPException(status, detail, headers={**NO_STORE, **headers})
