"""Basic-authenticated Docker Connection routes; device codes, access tokens, and refresh tokens are never serialized."""

from __future__ import annotations

import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response

from . import _auth, _publish
from ._errors import DockerAuthError, DockerUnavailable

_NO_STORE = {"Cache-Control": "no-store"}

# A connection Docker refuses is well-formed but lacks Cloud Sandboxes access, so it is not an auth failure.
_REJECTED_CONNECTION = "rejected this connection"


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/docker-login", tags=["Docker Connection"], dependencies=[Depends(_no_cache)])


def _fail(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail, headers=_NO_STORE)


def _call(action):
    try:
        return action()
    except HTTPException:
        raise
    except KeyError:
        raise _fail(404, "No Docker sign-in is in progress.") from None
    except TimeoutError:
        raise _fail(410, "The Docker sign-in expired. Start again.") from None
    except DockerAuthError as exc:
        if _REJECTED_CONNECTION in str(exc):
            raise _fail(
                422,
                "Docker Cloud refused this connection. Confirm the account has Cloud Sandboxes access, then sign in again.",
            ) from None
        raise _fail(403, "Docker sign-in was refused. Start again.") from None
    except DockerUnavailable:
        raise _fail(503, "Docker Cloud is temporarily unavailable. Try again.") from None
    except Exception:
        raise _fail(503, "Docker Connection is temporarily unavailable.") from None


def _state() -> dict:
    return {"connection": _auth.connection_status(), **_auth.public_pending()}


def _start() -> dict:
    pending = _auth.public_pending().get("pending")
    if pending and _expires_later(pending.get("expires_at")):
        return _state()
    _auth.start_device_flow()
    return _state()


def _expires_later(value) -> bool:
    """Compare the public ISO expiry without trusting a raw epoch."""
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() > time.time()
    except ValueError:
        return False


def _cancel() -> dict:
    _auth.cancel_device_flow()
    return _auth.public_pending()


def _disconnect() -> dict:
    _auth.clear_connection()
    _auth.cancel_device_flow()
    return {"connection": _auth.connection_status()}


@router.get("")
def status():
    return _call(_state)


@router.post("")
def start():
    return _call(_start)


@router.post("/poll")
def poll():
    return _call(_auth.poll_device_flow)


@router.post("/cancel")
def cancel():
    return _call(_cancel)


@router.delete("")
def disconnect():
    return _call(_disconnect)


def _publish_start() -> dict:
    try:
        return _publish.start()
    except _publish.PublishBusy:
        raise _fail(409, "An image publication is already running. Wait for it to finish.") from None
    except _publish.PublishRefused as exc:
        # The refusal names the step to complete first; it carries no token or response body.
        raise _fail(422, str(exc)) from None


@router.get("/publish")
def publish_status():
    return _call(_publish.status)


@router.post("/publish")
def publish_start():
    return _call(_publish_start)
