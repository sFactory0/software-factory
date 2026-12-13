"""A Factory-owned GitHub App mints one-repository, read-write installation tokens (ADR 0202).

The App private key never leaves the Factory Host. The App is installed on the
organization, and every token request names exactly one repository with
`contents: write` (plus the mandatory `metadata: read`), so the sandbox can clone,
fetch, and push to branches that repository's own protection rules allow. Tokens
expire after one hour and are revoked when the launch ends; a failed revocation is
recorded so the Dashboard can show it instead of silently keeping access alive.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

GITHUB_API = "https://api.github.com"
_API_VERSION = "2022-11-28"
_ACCEPT = "application/vnd.github+json"
_PERMISSIONS = {"contents": "write", "metadata": "read"}


class GitHubAppError(RuntimeError):
    """A GitHub App operation failed; the message is safe to show the operator."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class GitHubAppCredentials:
    app_id: str
    installation_id: str
    private_key: str


@dataclass(frozen=True)
class InstallationToken:
    token: str
    expires_at: str


def credentials() -> GitHubAppCredentials | None:
    """The saved App credentials, or None until all three values are configured."""
    from sandbox.host_config import HostConfig

    config = HostConfig()
    app_id = (config.resolve("github_app_id") or "").strip()
    installation_id = (config.resolve("github_app_installation_id") or "").strip()
    private_key = config.resolve("github_app_private_key") or ""
    if not (app_id and installation_id and private_key):
        return None
    return GitHubAppCredentials(app_id, installation_id, private_key)


def configured() -> bool:
    return credentials() is not None


def app_jwt(app: GitHubAppCredentials, *, now: int | None = None) -> str:
    """A short-lived RS256 JWT that authenticates as the GitHub App."""
    import jwt  # read when called: a sandbox CLI that never signs needs no extra dependency

    issued = int(time.time() if now is None else now)
    payload = {"iat": issued - 60, "exp": issued + 540, "iss": app.app_id}
    try:
        return jwt.encode(payload, app.private_key, algorithm="RS256")
    except Exception as exc:  # a malformed key is an operator error, not a crash
        raise GitHubAppError("The GitHub App private key could not sign a request.", status=400) from exc


def mint_repository_token(
    repository: str,
    *,
    app: GitHubAppCredentials | None = None,
    http_client: httpx.Client | None = None,
) -> InstallationToken:
    """Mint one read-write installation token scoped to exactly one repository."""
    app = app or credentials()
    if app is None:
        raise GitHubAppError("GitHub App access is not configured in Factory Settings.", status=409)
    parts = repository.split("/")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise GitHubAppError("A GitHub installation token needs a fully qualified owner/repository.", status=400)
    name = parts[1].strip()
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        response = client.post(
            f"{GITHUB_API}/app/installations/{app.installation_id}/access_tokens",
            headers=_headers(app_jwt(app)),
            json={"repositories": [name], "permissions": _PERMISSIONS},
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in (401, 403, 404):
        raise GitHubAppError(
            "GitHub rejected the saved GitHub App credentials for this repository.",
            status=response.status_code,
        )
    if response.status_code != 201:
        raise GitHubAppError(
            f"GitHub refused an installation token (HTTP {response.status_code}).",
            status=response.status_code,
        )
    try:
        payload = response.json()
    except ValueError:
        raise GitHubAppError("GitHub returned an unreadable installation token response.") from None
    token = str(payload.get("token") or "")
    expires_at = str(payload.get("expires_at") or "")
    if not token or not expires_at:
        raise GitHubAppError("GitHub returned no installation token.")
    return InstallationToken(token, expires_at)


def revoke_token(token: str, *, http_client: httpx.Client | None = None) -> None:
    """Revoke one installation token; an already-invalid token counts as revoked."""
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        response = client.delete(
            f"{GITHUB_API}/installation/token",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": _ACCEPT,
                "X-GitHub-Api-Version": _API_VERSION,
            },
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in (204, 401):
        return
    raise GitHubAppError(
        f"GitHub refused to revoke an installation token (HTTP {response.status_code}).",
        status=response.status_code,
    )


def verify_credentials(
    app: GitHubAppCredentials, *, http_client: httpx.Client | None = None
) -> dict[str, Any]:
    """Check the App key and installation with GitHub before they are stored."""
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    headers = _headers(app_jwt(app))
    try:
        identity = client.get(f"{GITHUB_API}/app", headers=headers)
        if identity.status_code in (401, 403):
            raise GitHubAppError("GitHub rejected the App ID and private key.", status=identity.status_code)
        if identity.status_code != 200:
            raise GitHubAppError(
                f"GitHub answered HTTP {identity.status_code} for the App.", status=identity.status_code
            )
        installation = client.get(
            f"{GITHUB_API}/app/installations/{app.installation_id}", headers=headers
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if installation.status_code == 404:
        raise GitHubAppError("GitHub did not find that App installation.", status=404)
    if installation.status_code in (401, 403):
        raise GitHubAppError("GitHub rejected the App installation.", status=installation.status_code)
    if installation.status_code != 200:
        raise GitHubAppError(
            f"GitHub answered HTTP {installation.status_code} for the installation.",
            status=installation.status_code,
        )
    identity_body = _body(identity)
    installation_body = _body(installation)
    return {
        "app_slug": str(identity_body.get("slug") or ""),
        "installation_account": str((installation_body.get("account") or {}).get("login") or ""),
        "repository_selection": str(installation_body.get("repository_selection") or ""),
    }


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": _ACCEPT,
        "X-GitHub-Api-Version": _API_VERSION,
    }


def _body(response: httpx.Response) -> dict[str, Any]:
    try:
        value = response.json()
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}
