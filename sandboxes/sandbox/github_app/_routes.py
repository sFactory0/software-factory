"""HTTP routes for the GitHub Organization Connection, App setup, and launch token exchange (ADR 0202, 0219)."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ._client import GitHubAppError
from ._connection_store import default_connection_store
from ._launch import CapabilityError, exchange, issue_for_launch, revoke_launch
from ._runtime import (
    complete_install_callback,
    complete_manifest_callback,
    connection_status,
    launch_connection_error,
    remove_connection,
    save_app_credentials,
    start_manifest_flow,
    verify_connection,
)
from ._store import default_github_launch_store

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}

management_router = APIRouter(prefix="/api/github-app", tags=["github-app"])
device_router = APIRouter(prefix="/api/device-access", tags=["github-app"])


class GitHubAppBody(BaseModel):
    app_id: str = ""
    installation_id: str = ""
    private_key: str = ""


class ManifestStartBody(BaseModel):
    account_type: str = "organization"
    organization: str = ""
    return_url: str | None = None


class LaunchCredentialBody(BaseModel):
    repository: str
    sandbox_id: str
    backend: str = "openshell"


class GitHubTokenBody(BaseModel):
    credential: str = ""


def _no_cache(response: Response) -> None:
    response.headers.update(_NO_STORE)


def _error_status(exc: GitHubAppError, *, fallback: int = 400) -> int:
    if exc.status is None:
        return status.HTTP_503_SERVICE_UNAVAILABLE
    if exc.status in (401, 403, 404, 409, 422):
        return exc.status
    return fallback


def _raise_http(exc: GitHubAppError, *, fallback: int = 400) -> None:
    raise HTTPException(_error_status(exc, fallback=fallback), str(exc), headers=_NO_STORE) from None


def _redirect_with(return_url: str | None, **params: str) -> RedirectResponse:
    target = (return_url or "/settings?section=connections").strip()
    parsed = urlsplit(target)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update({key: value for key, value in params.items() if value})
    location = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/settings", urlencode(query), ""))
    return RedirectResponse(location, status_code=status.HTTP_303_SEE_OTHER, headers=_NO_STORE)


@management_router.get("")
def github_app_status(response: Response) -> dict:
    _no_cache(response)
    return connection_status()


@management_router.put("")
def save_github_app(body: GitHubAppBody, response: Response) -> dict:
    """Verify and store manually supplied App credentials (import/recovery path)."""
    _no_cache(response)
    try:
        return save_app_credentials(
            app_id=body.app_id.strip(),
            installation_id=body.installation_id.strip(),
            private_key=body.private_key,
        )
    except GitHubAppError as exc:
        _raise_http(exc, fallback=status.HTTP_400_BAD_REQUEST)
    raise AssertionError("unreachable")


@management_router.post("/verify")
def verify_github_app(response: Response) -> dict:
    """Check the saved connection again without replacing it."""
    _no_cache(response)
    try:
        return verify_connection()
    except GitHubAppError as exc:
        _raise_http(exc, fallback=status.HTTP_400_BAD_REQUEST)
    raise AssertionError("unreachable")


@management_router.delete("")
def remove_github_app(response: Response) -> dict:
    _no_cache(response)
    return remove_connection()


@management_router.post("/connection/manifest")
def start_connection_manifest(body: ManifestStartBody, request: Request, response: Response) -> dict:
    _no_cache(response)
    origin = (request.headers.get("origin") or "").strip()
    if not origin:
        from sandbox.trusted_devices._bundle import public_origin

        origin = public_origin() or ""
    try:
        return start_manifest_flow(
            account_type=body.account_type,
            organization=body.organization,
            origin=origin,
            return_url=body.return_url,
        )
    except GitHubAppError as exc:
        _raise_http(exc, fallback=status.HTTP_422_UNPROCESSABLE_ENTITY)
    raise AssertionError("unreachable")


@management_router.post("/connection/verify")
def verify_connection_route(response: Response) -> dict:
    _no_cache(response)
    try:
        return verify_connection()
    except GitHubAppError as exc:
        _raise_http(exc, fallback=status.HTTP_400_BAD_REQUEST)
    raise AssertionError("unreachable")


@management_router.delete("/connection")
def remove_connection_route(response: Response) -> dict:
    _no_cache(response)
    return {"removed": remove_connection()["removed"]}


@management_router.get("/connection/callback")
def connection_callback(
    request: Request,
    code: str = "",
    state: str = "",
    installation_id: str = "",
    setup_action: str = "",
):
    """GitHub redirects here after App creation and again after installation."""
    store = default_connection_store()
    if code:
        flow = store.get_flow(state)
        try:
            result = complete_manifest_callback(code=code, state=state, store=store)
        except GitHubAppError as exc:
            if flow and flow.return_url:
                return _redirect_with(flow.return_url, github_app="error", github_app_error=str(exc))
            raise HTTPException(_error_status(exc), str(exc), headers=_NO_STORE) from None
        return RedirectResponse(result["redirect_url"], status_code=status.HTTP_303_SEE_OTHER, headers=_NO_STORE)
    flow = store.get_flow(state)
    try:
        result = complete_install_callback(
            installation_id=installation_id, state=state, setup_action=setup_action, store=store
        )
    except GitHubAppError as exc:
        if flow and flow.return_url:
            return _redirect_with(flow.return_url, github_app="error", github_app_error=str(exc))
        raise HTTPException(_error_status(exc), str(exc), headers=_NO_STORE) from None
    return _redirect_with(result.get("return_url"), github_app="connected")


@management_router.post("/launch-credentials", status_code=status.HTTP_201_CREATED)
def create_launch_credential(body: LaunchCredentialBody, response: Response) -> dict:
    """Issue a capability URL for a CLI launch that cannot reach the store directly."""
    _no_cache(response)
    try:
        problem = launch_connection_error()
        if problem:
            raise GitHubAppError(problem, status=409)
        env = issue_for_launch(body.repository, body.sandbox_id, backend=body.backend)
    except GitHubAppError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    url = env.get("FACTORY_GITHUB_TOKEN_URL")
    capability = env.get("FACTORY_GITHUB_CAPABILITY")
    if not url or not capability:
        raise HTTPException(status.HTTP_409_CONFLICT, "GitHub App access is not configured.")
    return {"url": url, "capability": capability}


@management_router.get("/launches")
def list_launch_credentials(response: Response) -> dict:
    _no_cache(response)
    return {"launches": default_github_launch_store().list()}


@management_router.post("/launches/{sandbox_id}/revoke")
def revoke_launch_credentials(sandbox_id: str, response: Response) -> dict:
    _no_cache(response)
    return revoke_launch(sandbox_id)


@device_router.post("/github-token")
def github_token(body: GitHubTokenBody, response: Response) -> dict:
    """Exchange a launch capability for a fresh, one-repository installation token."""
    _no_cache(response)
    try:
        token, expires_at = exchange(body.credential)
    except CapabilityError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc), headers=_NO_STORE) from None
    except GitHubAppError as exc:
        code = (
            status.HTTP_409_CONFLICT
            if exc.status in (409, 422)
            else status.HTTP_503_SERVICE_UNAVAILABLE
        )
        raise HTTPException(code, str(exc), headers=_NO_STORE) from None
    return {"token": token, "expires_at": expires_at}
