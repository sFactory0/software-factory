"""The Dashboard's Factory Host connection routes (ADR 0185): candidate load, probe, verify, activate, and test."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import _factory_host
from ._errors import Rejected, Unavailable
from ._service import HostConfig

_NO_STORE = {"Cache-Control": "no-store"}


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/factory-host", tags=["Factory Host Connection"], dependencies=[Depends(_no_cache)])


def _fail(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail, headers=_NO_STORE)


def _call(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except Rejected as exc:
        raise _fail(422, str(exc)) from None
    except Unavailable as exc:
        raise _fail(503, str(exc)) from None
    except Exception:
        raise _fail(503, "The Factory Host connection could not be checked.") from None


class ProbeBody(BaseModel):
    host: Any = None
    port: Any = None


class ActivateBody(BaseModel):
    # Loosely typed so a validation error can never echo a submitted private key.
    host: Any = None
    user: Any = None
    port: Any = None
    private_key: Any = None
    fingerprints: Any = None
    use_project_store_key: Any = None


@router.get("")
def connection_view():
    return _call(_factory_host.view, HostConfig())


@router.get("/candidate")
def connection_candidate():
    return _call(_factory_host.candidate)


@router.post("/probe")
def probe_host(body: ProbeBody):
    if not isinstance(body.host, str) or not isinstance(body.port, (str, int)) or isinstance(body.port, bool):
        raise _fail(422, "Enter the host name and SSH port.")
    value = _call(_factory_host.probe, body.host, body.port)
    return {**value, "detail": "Compare one fingerprint with the host before confirming it."}


@router.post("/activate")
def activate_connection(body: ActivateBody):
    if not isinstance(body.host, str) or not isinstance(body.user, str) or not isinstance(body.port, (str, int)) or isinstance(body.port, bool):
        raise _fail(422, "Enter the host name, SSH user, and port.")
    fingerprints = body.fingerprints if isinstance(body.fingerprints, list) else []
    private_key = body.private_key if isinstance(body.private_key, str) else None
    use_project_store_key = body.use_project_store_key is True
    return _call(
        _factory_host.activate, body.host, body.user, body.port, fingerprints, private_key,
        config=HostConfig(), use_project_store_key=use_project_store_key,
    )


@router.post("/test")
def test_connection():
    return _call(_factory_host.test_saved, config=HostConfig())
