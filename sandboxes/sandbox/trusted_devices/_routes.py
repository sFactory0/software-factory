"""Trusted Device management routes and the token-authenticated device delivery routes."""

from __future__ import annotations

from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from . import _bundle, _client_links, _service, _state, _tailscale_service

_NO_STORE = {"Cache-Control": "no-store"}


def _no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


management_router = APIRouter(
    prefix="/api/trusted-devices", tags=["trusted-devices"], dependencies=[Depends(_no_cache)]
)
device_router = APIRouter(prefix="/api/device-access", tags=["trusted-devices"])


class ProbeBody(BaseModel):
    pairing_url: str = ""
    tailscale_device_id: str | None = None


class TailscaleLoginBody(BaseModel):
    hostname: str = ""
    tag: str = ""


class TailscaleHostBody(BaseModel):
    auth_key: str = ""
    hostname: str = ""


class TailscaleConnectBody(BaseModel):
    device_id: str = ""
    user: str = ""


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
    return _call(_service.probe, _store(), body.pairing_url, tailscale_device_id=body.tailscale_device_id)


@management_router.get("/tailscale")
def tailscale_connection():
    return _call(_tailscale_service.view, _store())


@management_router.post("/tailscale/host/login")
def login_tailscale_host(body: TailscaleLoginBody):
    return _call(_tailscale_service.login_host, _store(), body.hostname, body.tag)


@management_router.post("/tailscale/host/check")
def check_tailscale_host():
    return _call(_tailscale_service.check_host, _store())


@management_router.post("/tailscale/host/install")
def install_tailscale_host():
    return _call(_tailscale_service.install_host, _store())


@management_router.post("/tailscale/host/join")
def join_tailscale_host(body: TailscaleHostBody):
    return _call(_tailscale_service.join_host, _store(), body.auth_key, body.hostname)


@management_router.post("/tailscale/scan")
def scan_tailscale_devices():
    return _call(_tailscale_service.scan, _store())


@management_router.post("/tailscale/connect")
def connect_tailscale_device(body: TailscaleConnectBody):
    return _call(_client_links.connect, _store(), body.device_id, body.user)


@management_router.post("/{device_id}/t3-links")
def generate_trusted_device_t3_link(device_id: str):
    return _call(_client_links.t3_link, _store(), device_id)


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
    install_match = _bundle.matches(token, row.install_token_hash)
    client_match = _bundle.matches(token, row.client_token_hash) and row.access_state != "removing"
    if not install_match and not client_match:
        raise HTTPException(401, "The install link is invalid or expired.", headers=_NO_STORE)
    if install_match and not client_match and _service.time.time() > row.install_token_expires_at:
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


@device_router.post("/device-token")
async def device_token(request: Request):
    """Return a short-lived GitHub installation token to an installed device; the App key stays on the host."""
    token = _bearer(request)
    form = await _form(request)
    from . import _token

    result = _call(_token.device_token, _store(), form.get("device_id", ""), token)
    return JSONResponse(result, headers=_NO_STORE)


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
