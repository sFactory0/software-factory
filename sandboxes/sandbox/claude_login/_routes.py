"""Operator-only Claude PKCE login routes, separate from the sandbox Bearer status endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import _authority
from ._models import PoolView, Record, Scope
from ._oauth import exchange_code, parse_submitted_code


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


login_router = APIRouter(
    prefix="/api/claude-admin",
    tags=["Claude Profiles"],
    dependencies=[Depends(_no_cache)],
)


def _op(action: str, scope: Scope, **params):
    from sandbox.apps._store import get_default_store

    try:
        return get_default_store().claude_profile_operation(action, scope.model_dump(), **params)
    except ValueError as exc:
        raise HTTPException(409 if action != "status" else 400, str(exc)) from None
    except Exception:
        raise HTTPException(
            503,
            "Claude profile service is unavailable; reservations have not been bypassed",
        ) from None


@login_router.get("", response_model=PoolView)
def profile_status(profile: str | None = None, testing: bool = False):
    from sandbox.apps._store import get_default_store

    scope = Scope(profile=profile, testing=testing)
    try:
        modal_profile, environment, client, prefix = _authority.resolve_scope(scope)
        profiles = _authority.list_profiles(prefix, client, create=True, environment=environment)
        volume_ids = {item.label: item.volume.object_id for item in profiles}
        state_info = get_default_store().claude_profile_status_records(
            scope.model_dump(), volume_ids=volume_ids
        )
        if state_info.get("needs_reconcile"):
            return _op("status", scope)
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
        raise HTTPException(
            503,
            "Claude profile service is unavailable; reservations have not been bypassed",
        ) from None


@login_router.post("/{label}/login", status_code=202)
def start_login(label: str, scope: Scope):
    return _op("start", scope, label=label)["attempt"]


class Completion(Scope):
    code: str


@login_router.post("/{label}/login/{attempt_id}/complete")
def complete_login(label: str, attempt_id: str, body: Completion):
    scope = Scope(profile=body.profile, testing=body.testing)
    pkce = _op("get_pkce", scope, label=label, attempt_id=attempt_id)
    try:
        code = parse_submitted_code(body.code, pkce["state"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None

    claimed = _op("claim_complete", scope, label=label, attempt_id=attempt_id)
    try:
        creds, config, meta = exchange_code(code, claimed["state"], claimed["verifier"])
    except ValueError:
        _op("fail", scope, label=label, attempt_id=attempt_id)
        raise HTTPException(400, "Claude sign-in could not complete. Retry the login.") from None

    return _op(
        "publish",
        scope,
        label=label,
        attempt_id=attempt_id,
        credentials=creds,
        config=config,
        account=meta.get("account"),
    )


@login_router.post("/{label}/refresh")
def refresh_owner(label: str, scope: Scope):
    return _op("refresh_owner", scope, label=label)


@login_router.post("/{label}/login/{attempt_id}/cancel")
def cancel_login(label: str, attempt_id: str, scope: Scope):
    return _op("cancel", scope, label=label, attempt_id=attempt_id)


class SandboxClaim(Scope):
    name: str
    app: str
    expected_prefix: str


@login_router.post("/sandbox/reserve")
def reserve_sandbox(payload: SandboxClaim):
    return _op(
        "reserve_sandbox",
        Scope(profile=payload.profile, testing=payload.testing),
        name=payload.name,
        app=payload.app,
        expected_prefix=payload.expected_prefix,
    )
