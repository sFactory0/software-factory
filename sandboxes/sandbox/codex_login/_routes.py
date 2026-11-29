"""Operator-only login API, separate from the sandbox Bearer status endpoint."""

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ._models import PoolView, Record, Scope
from . import _authority

def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


login_router = APIRouter(prefix="/api/codex-admin", tags=["Codex Profiles"], dependencies=[Depends(_no_cache)])
_dispatch: Callable | None = None


def set_login_dispatcher(dispatch):
    global _dispatch
    _dispatch = dispatch


def _operation(action, scope, **params):
    from sandbox.apps._store import get_default_store
    try:
        return get_default_store().codex_profile_operation(action, scope.model_dump(), **params)
    except ValueError as exc:
        raise HTTPException(409 if action != "status" else 400, str(exc)) from None
    except Exception:
        raise HTTPException(503, "Codex profile service is unavailable; reservations have not been bypassed") from None


@login_router.get("", response_model=PoolView)
def profile_status(profile: str | None = None, testing: bool = False):
    from sandbox.apps._store import get_default_store

    scope = Scope(profile=profile, testing=testing)
    try:
        modal_profile, environment, client, prefix = _authority.resolve_scope(scope)
        profiles = _authority.list_profiles(prefix, client, create=True, environment=environment)
        volume_ids = {item.label: item.volume.object_id for item in profiles}
        state_info = get_default_store().codex_profile_status_records(scope.model_dump(), volume_ids=volume_ids)
        if state_info.get("needs_reconcile"):
            return _operation("status", scope)
        records = {
            label: Record.model_validate(raw)
            for label, raw in (state_info.get("records") or {}).items()
        }
        return _authority.build_pool_view(modal_profile, environment, testing, prefix, profiles, records)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except Exception:
        raise HTTPException(503, "Codex profile service is unavailable; reservations have not been bypassed") from None


@login_router.post("/{label}/login", status_code=202)
def start_login(label: str, scope: Scope):
    if _dispatch is None:
        raise HTTPException(503, "Codex login worker is not configured")
    result = _operation("start", scope, label=label)
    attempt = result["attempt"]
    if result["dispatch"]:
        try:
            _dispatch(scope.model_dump(), label, attempt["id"])
        except Exception:
            _operation("fail", scope, label=label, attempt_id=attempt["id"])
            raise HTTPException(503, "Codex login worker could not be dispatched") from None
    return attempt


@login_router.post("/{label}/refresh")
def refresh_owner(label: str, scope: Scope):
    return _operation("refresh_owner", scope, label=label)


@login_router.post("/{label}/login/{attempt_id}/cancel")
def cancel_login(label: str, attempt_id: str, scope: Scope):
    return _operation("cancel", scope, label=label, attempt_id=attempt_id)


class SandboxClaim(Scope):
    name: str
    app: str
    expected_prefix: str


@login_router.post("/sandbox/reserve")
def reserve_sandbox(payload: SandboxClaim):
    return _operation("reserve_sandbox", Scope(profile=payload.profile, testing=payload.testing),
                      name=payload.name, app=payload.app, expected_prefix=payload.expected_prefix)
