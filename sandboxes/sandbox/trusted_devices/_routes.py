"""Trusted Device management routes and the token-authenticated device delivery routes."""

from __future__ import annotations

import secrets
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import _bundle, _service, _state

_NO_STORE = {"Cache-Control": "no-store"}


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


management_router = APIRouter(
    prefix="/api/trusted-devices", tags=["trusted-devices"], dependencies=[Depends(_no_cache)]
)
device_router = APIRouter(prefix="/api/device-access", tags=["trusted-devices"])


class ProbeBody(BaseModel):
    pairing_url: str = ""


def _fail(exc: _service.TrustedDeviceError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc), headers=_NO_STORE)


def _call(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except _service.TrustedDeviceError as exc:
        raise _fail(exc) from None
    except _bundle.BundleError as exc:
        raise HTTPException(409, str(exc), headers=_NO_STORE) from None
    except Exception:
        raise HTTPException(502, "The device operation could not be completed.", headers=_NO_STORE) from None


def _store():
    from sandbox.apps import get_default_store

    return get_default_store()


@management_router.get("")
def list_trusted_devices():
    return _call(_service.list_devices, _store())


@management_router.post("/probe")
def probe_trusted_device(body: ProbeBody):
    return _call(_service.probe, _store(), body.pairing_url)


@management_router.post("/{device_id}/install")
def install_trusted_device(device_id: str):
    return _call(_service.install, _store(), device_id)


@management_router.post("/{device_id}/test")
def test_trusted_device(device_id: str):
    return _call(_service.test, _store(), device_id)


@management_router.post("/{device_id}/refresh")
def refresh_trusted_device(device_id: str):
    return _call(_service.refresh, _store(), device_id)


@management_router.delete("/{device_id}")
def remove_trusted_device(device_id: str):
    return _call(_service.remove, _store(), device_id)


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "A device credential is required.", headers=_NO_STORE)
    token = header[7:].strip()
    if not token or len(token) > 512:
        raise HTTPException(401, "A device credential is required.", headers=_NO_STORE)
    return token


async def _form(request: Request) -> dict[str, str]:
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if length > 65536:
        raise HTTPException(413, "The device request is too large.", headers=_NO_STORE)
    body = await request.body()
    if len(body) > 65536:
        raise HTTPException(413, "The device request is too large.", headers=_NO_STORE)
    try:
        values = parse_qs(body.decode("utf-8"), keep_blank_values=True)
    except UnicodeDecodeError:
        raise HTTPException(400, "The device request is malformed.", headers=_NO_STORE) from None
    return {key: items[0] for key, items in values.items() if items}


@device_router.get("/installer.sh", response_class=PlainTextResponse)
def installer(request: Request, device: str = ""):
    token = _bearer(request)
    try:
        row = _service._record(_state.read(_store()), device)
    except _service.TrustedDeviceError as exc:
        raise _fail(exc) from None
    if not _bundle.matches(token, row.install_token_hash):
        raise HTTPException(401, "The install link is invalid or expired.", headers=_NO_STORE)
    if _service.time.time() > row.install_token_expires_at:
        raise HTTPException(401, "The install link expired.", headers=_NO_STORE)
    return PlainTextResponse(_bundle.installer_script(), headers=_NO_STORE)


@device_router.post("/install")
async def install_device(request: Request):
    token = _bearer(request)
    form = await _form(request)
    device_id = form.get("device_id", "")
    ciphertext = _call(
        _service.device_install,
        _store(),
        device_id,
        token,
        form.get("certificate"),
        form.get("ssh_public_key"),
    )
    return Response(ciphertext, media_type="application/x-pem-file", headers=_NO_STORE)


@device_router.post("/bundle")
async def device_bundle(request: Request):
    token = _bearer(request)
    form = await _form(request)
    ciphertext = _call(
        _service.device_bundle,
        _store(),
        form.get("device_id", ""),
        token,
    )
    return Response(ciphertext, media_type="application/x-pem-file", headers=_NO_STORE)


@device_router.get("/openshell-image")
def openshell_image(request: Request, id: str = ""):
    """Deliver one short-lived OpenShell build context to the device that requested it."""
    token = _bearer(request)
    if not secrets.compare_digest(token, id or ""):
        raise HTTPException(401, "The OpenShell build token is invalid.", headers=_NO_STORE)
    from sandbox.openshell import _tokens

    payload = _tokens.take(token)
    if payload is None:
        raise HTTPException(401, "The OpenShell build token expired.", headers=_NO_STORE)
    return Response(payload, media_type="application/gzip", headers=_NO_STORE)
