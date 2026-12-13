"""HTTP routes for GitHub App settings and the launch token exchange (ADR 0202)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from sandbox.host_config._errors import Unavailable

from ._client import GitHubAppCredentials, GitHubAppError, verify_credentials
from ._launch import exchange, issue_for_launch, revoke_launch
from ._store import default_github_launch_store

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_KEYS = ("github_app_id", "github_app_installation_id", "github_app_private_key")

management_router = APIRouter(prefix="/api/github-app", tags=["github-app"])
device_router = APIRouter(prefix="/api/device-access", tags=["github-app"])


class GitHubAppBody(BaseModel):
    app_id: str = ""
    installation_id: str = ""
    private_key: str = ""


class LaunchCredentialBody(BaseModel):
    repository: str
    sandbox_id: str


class GitHubTokenBody(BaseModel):
    credential: str = ""


def _no_cache(response: Response) -> None:
    response.headers.update(_NO_STORE)


def _config():
    from sandbox.host_config import HostConfig

    return HostConfig()


@management_router.get("")
def github_app_status(response: Response) -> dict:
    _no_cache(response)
    config = _config()
    return {
        "configured": config.resolve("github_app_private_key") is not None
        and config.resolve("github_app_id") is not None
        and config.resolve("github_app_installation_id") is not None,
        "settings": [config.view(key) for key in _KEYS[:2]],
        "private_key": config.view("github_app_private_key"),
        "pending_cleanup": default_github_launch_store().pending_cleanup(),
    }


@management_router.put("")
def save_github_app(body: GitHubAppBody, response: Response) -> dict:
    """Verify the App with GitHub, then store its ID, installation ID, and private key."""
    _no_cache(response)
    app = GitHubAppCredentials(body.app_id.strip(), body.installation_id.strip(), body.private_key)
    if not (app.app_id and app.installation_id and app.private_key):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Enter the App ID, installation ID, and private key.")
    try:
        details = verify_credentials(app)
    except GitHubAppError as exc:
        code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.status is None else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, str(exc)) from None
    config = _config()
    try:
        config.save("github_app_id", app.app_id)
        config.save("github_app_installation_id", app.installation_id)
        config.save("github_app_private_key", app.private_key)
    except Unavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - host config errors carry fixed, safe text
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    return {"configured": True, **details}


@management_router.post("/verify")
def verify_github_app(response: Response) -> dict:
    """Check the saved App again without changing it."""
    _no_cache(response)
    config = _config()
    app = GitHubAppCredentials(
        (config.resolve("github_app_id") or "").strip(),
        (config.resolve("github_app_installation_id") or "").strip(),
        config.resolve("github_app_private_key") or "",
    )
    if not (app.app_id and app.installation_id and app.private_key):
        raise HTTPException(status.HTTP_409_CONFLICT, "GitHub App access is not configured.")
    try:
        return {"configured": True, **verify_credentials(app)}
    except GitHubAppError as exc:
        code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.status is None else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, str(exc)) from None


@management_router.delete("")
def remove_github_app(response: Response) -> dict:
    _no_cache(response)
    config = _config()
    removed = {key: config.remove(key) for key in reversed(_KEYS)}
    return {"removed": any(removed.values()), "keys": removed}


@management_router.post("/launch-credentials", status_code=status.HTTP_201_CREATED)
def create_launch_credential(body: LaunchCredentialBody, response: Response) -> dict:
    """Issue a capability URL for a CLI launch that cannot reach the store directly."""
    _no_cache(response)
    try:
        env = issue_for_launch(body.repository, body.sandbox_id)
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
    except GitHubAppError as exc:
        code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if exc.status is None or exc.status >= 500 or exc.status == 409
            else status.HTTP_401_UNAUTHORIZED
        )
        raise HTTPException(code, str(exc), headers=_NO_STORE) from None
    return {"token": token, "expires_at": expires_at}
