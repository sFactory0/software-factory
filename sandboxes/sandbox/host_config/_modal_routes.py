"""Basic-authenticated Modal Profile routes. Tokens are accepted, verified, and stored, and never returned."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache

from . import _modal_login
from ._errors import Conflict, Rejected, Unavailable, UnknownLoginAttempt, UnknownProfile
from ._modal_profiles import ModalProfiles
from ._validators import MAX_VALUE_LENGTH

router = APIRouter(prefix="/api/host-config/modal-profiles", tags=["Host Configuration"], dependencies=[Depends(_no_cache)])


def _call(action: str, *args):
    try:
        return getattr(ModalProfiles(), action)(*args)
    except UnknownProfile:
        raise _fail(404, "Unknown Modal Profile.") from None
    except Conflict as exc:
        raise _fail(409, str(exc)) from None
    except Rejected as exc:
        raise _fail(422, str(exc)) from None
    except Unavailable as exc:
        raise _fail(503, str(exc) or "Modal could not be reached, so these credentials were not checked.") from None
    except HTTPException:
        raise
    except Exception:
        # Never echo the exception: it may carry a submitted token.
        raise _fail(503, "Modal Profiles are temporarily unavailable.") from None


class TokenBody(BaseModel):
    # Typed loosely so a validation error can never echo a submitted token back.
    name: Any = None
    token_id: Any = None
    token_secret: Any = None
    environment: Any = None


def _text(value: Any, label: str, *, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise _fail(422, f"Send {label} as a string.")
    if len(value) > MAX_VALUE_LENGTH:
        raise _fail(422, f"{label[0].upper()}{label[1:]} must be at most {MAX_VALUE_LENGTH} characters.")
    return value


def _credentials(body: TokenBody) -> tuple[str, str]:
    return _text(body.token_id, "the token ID"), _text(body.token_secret, "the token secret")


def _login_call(run):
    try:
        return run()
    except UnknownLoginAttempt:
        raise _fail(404, "Unknown or interrupted Modal sign-in attempt. Start again.") from None
    except UnknownProfile:
        raise _fail(404, "Unknown Modal Profile.") from None
    except Conflict as exc:
        raise _fail(409, str(exc)) from None
    except Rejected as exc:
        raise _fail(422, str(exc)) from None
    except Unavailable as exc:
        raise _fail(503, str(exc) or "Modal could not start the sign-in. Try again.") from None
    except HTTPException:
        raise
    except Exception:
        # The exception may carry a returned token; publish fixed text only.
        raise _fail(503, "Modal sign-in is temporarily unavailable.") from None


class LoginBody(BaseModel):
    name: Any = None
    environment: Any = None
    mode: Any = None


@router.post("/login", status_code=201)
def start_login(body: LoginBody):
    name = _text(body.name, "the name")
    environment = _text(body.environment, "the environment", required=False)
    mode = _text(body.mode, "the mode", required=False) or "add"
    if mode not in {"add", "replace"}:
        raise _fail(422, "Send the mode as add or replace.")
    return _login_call(lambda: _modal_login.start(ModalProfiles(), name, environment, replace=mode == "replace"))


@router.get("/login/{attempt_id}")
def login_status(attempt_id: str):
    return _login_call(lambda: _modal_login.status(attempt_id))


@router.post("/login/{attempt_id}/cancel")
def cancel_login(attempt_id: str):
    return _login_call(lambda: _modal_login.cancel(attempt_id))


@router.get("")
def list_profiles():
    return _call("overview")


@router.post("", status_code=201)
def add_profile(body: TokenBody):
    token_id, token_secret = _credentials(body)
    return _call("add", _text(body.name, "the name"), token_id, token_secret, _text(body.environment, "the environment", required=False))


@router.put("/{name}/token")
def update_token(name: str, body: TokenBody):
    return _call("update_token", name, *_credentials(body))


@router.put("/{name}/default")
def set_default(name: str):
    return _call("set_default", name)


@router.delete("/{name}")
def remove_profile(name: str):
    return _call("remove", name)
