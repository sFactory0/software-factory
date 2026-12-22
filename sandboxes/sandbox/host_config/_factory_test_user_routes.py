"""GET /api/factory-test-user (ADR 0234): the Factory Test User that run-project signs in with, read at run time.

Only a sandbox credential holding the ``factory-test-user`` action may read it, and the Dashboard login may not: the
route is for sandboxes that run run-project. Nothing here writes, and the response is never logged.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from sandbox._auth import sandbox_scope
from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache

from ._service import HostConfig

FACTORY_TEST_USER_ACTION = "factory-test-user"

router = APIRouter(prefix="/api/factory-test-user", tags=["Factory Test User"], dependencies=[Depends(_no_cache)])


@router.get("")
def read_factory_test_user(request: Request) -> dict:
    scope = sandbox_scope(request)
    if scope is None or not scope.allows(FACTORY_TEST_USER_ACTION):
        raise _fail(403, "This route needs a sandbox credential with the factory-test-user action.")
    try:
        config = HostConfig()
        if config.resolve("factory_test_user_enabled") != "true":
            return {"enabled": False}
        email = config.resolve("factory_test_user_email")
        name = config.resolve("factory_test_user_name")
        password = config.resolve("factory_test_user_password")
    except Exception:  # noqa: BLE001 - never echo a stored value or the exception that may carry one
        raise _fail(503, "The Factory Test User is temporarily unavailable.") from None
    if not (email and password):
        raise _fail(409, "The Factory Test User is enabled but has no email or password saved.")
    return {"enabled": True, "email": email, "name": name or "", "password": password}
