"""Basic-authenticated dashboard management; reusable credentials are never serialized."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ._service import AccountService


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/antigravity-admin", tags=["Antigravity Profiles"], dependencies=[Depends(_no_cache)])


def _call(action, *args):
    try:
        return getattr(AccountService(), action)(*args)
    except KeyError:
        raise HTTPException(404, "Antigravity account not found.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    except Exception:
        raise HTTPException(503, "Antigravity account service is temporarily unavailable.") from None


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class Completion(BaseModel):
    code: str = Field(min_length=1, max_length=8192)


@router.get("")
def status():
    return _call("view")


@router.post("", status_code=201)
def add(body: Name):
    return _call("add", body.name)


@router.post("/{account_id}/rename")
def rename(account_id: str, body: Name):
    return _call("rename", account_id, body.name)


@router.post("/{account_id}/primary")
def set_primary(account_id: str):
    return _call("set_primary", account_id)


@router.delete("/{account_id}")
def remove(account_id: str):
    _call("remove", account_id)
    return {"removed": True}


@router.post("/{account_id}/login", status_code=202)
def login(account_id: str):
    return _call("begin", account_id)


@router.post("/{account_id}/login/{attempt_id}/complete", status_code=202)
def complete(account_id: str, attempt_id: str, body: Completion):
    return _call("complete", account_id, attempt_id, body.code)


@router.post("/{account_id}/login/{attempt_id}/cancel")
def cancel(account_id: str, attempt_id: str):
    return _call("cancel", account_id, attempt_id)
