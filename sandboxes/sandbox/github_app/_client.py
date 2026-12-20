"""A Factory-owned GitHub App identity and installation tokens.

The App private key never leaves the Factory Host. Runtime operations use one
installation token scoped by the App's declared permissions; Development
Sandboxes receive a launch capability minted for exactly one repository (ADR 0202, 0219). Installation tokens expire within an hour and are cached only until near
expiry. The repository-scoped path remains for sandbox capabilities.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

GITHUB_API = "https://api.github.com"
API_VERSION = "2022-11-28"
ACCEPT = "application/vnd.github+json"
# A sandbox token reaches one repository: its code, workflow files, manual workflow dispatches,
# issues and pull requests (ADR 0202, amended 2026-12-19). Repository workflows run only by
# manual dispatch (ADR 0179); no automatic trigger or dispatch is authorized, and administration
# and the App's other permissions are never requested for a sandbox.
SANDBOX_PERMISSIONS = {
    "contents": "write",
    "actions": "write",
    "workflows": "write",
    "issues": "write",
    "pull_requests": "write",
    "metadata": "read",
}
RUNTIME_PERMISSIONS = {
    "metadata": "read",
    "contents": "write",
    "actions": "write",
    "workflows": "write",
    "issues": "write",
    "pull_requests": "write",
}
REQUIRED_PERMISSION_LEVELS = {
    "contents": "write", "actions": "write", "workflows": "write", "issues": "write", "pull_requests": "write",
}
_LEVELS = {"read": 1, "write": 2, "admin": 3}
_PERMISSION_LABELS = {
    "contents": "Contents", "actions": "Actions", "workflows": "Workflows", "issues": "Issues",
    "pull_requests": "Pull requests",
}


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


@dataclass(frozen=True)
class ManifestApp:
    app_id: str
    slug: str
    private_key: str
    client_id: str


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


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": ACCEPT, "X-GitHub-Api-Version": API_VERSION}


def _body(response: httpx.Response) -> dict[str, Any]:
    try:
        value = response.json()
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _request_error(response: httpx.Response, message: str) -> GitHubAppError:
    if response.status_code in (401, 403):
        return GitHubAppError(message, status=response.status_code)
    return GitHubAppError(f"{message} (HTTP {response.status_code})", status=response.status_code)


def verify_app_identity(
    app_id: str, private_key: str, *, http_client: httpx.Client | None = None
) -> dict[str, str]:
    """Check an App ID and private key with GitHub, without storing them."""
    app = GitHubAppCredentials(app_id, "", private_key)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        identity = client.get(f"{GITHUB_API}/app", headers=_headers(app_jwt(app)))
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if identity.status_code in (401, 403):
        raise GitHubAppError("GitHub rejected the App ID and private key.", status=identity.status_code)
    if identity.status_code != 200:
        raise GitHubAppError(f"GitHub answered HTTP {identity.status_code} for the App.", status=identity.status_code)
    body = _body(identity)
    slug = str(body.get("slug") or "")
    if not slug:
        raise GitHubAppError("GitHub returned no slug for the GitHub App.")
    return {"app_slug": slug}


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
        if not app.installation_id:
            body = _body(identity)
            return {"app_slug": str(body.get("slug") or ""), "installation_account": "", "repository_selection": ""}
        installation = client.get(
            f"{GITHUB_API}/app/installations/{app.installation_id}", headers=headers
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if installation.status_code == 404:
        raise GitHubAppError(
            "GitHub did not find that App installation. Install the GitHub App on the organization and reconnect.",
            status=404,
        )
    if installation.status_code in (401, 403):
        raise GitHubAppError("GitHub rejected the App installation.", status=installation.status_code)
    if installation.status_code != 200:
        raise GitHubAppError(
            f"GitHub answered HTTP {installation.status_code} for the installation.",
            status=installation.status_code,
        )
    identity_body = _body(identity)
    installation_body = _body(installation)
    account = installation_body.get("account") if isinstance(installation_body.get("account"), dict) else {}
    permissions = installation_body.get("permissions") if isinstance(installation_body.get("permissions"), dict) else {}
    return {
        "app_slug": str(identity_body.get("slug") or ""),
        "installation_account": str(account.get("login") or ""),
        "account_type": str(account.get("type") or ""),
        "repository_selection": str(installation_body.get("repository_selection") or ""),
        "suspended_at": installation_body.get("suspended_at"),
        "permissions": {str(k): str(v) for k, v in permissions.items()},
    }


def missing_permission_labels(permissions: dict[str, Any] | None) -> list[str]:
    """The required installation permissions missing from a GitHub permission map, operator-readable."""
    values = permissions if isinstance(permissions, dict) else {}
    missing: list[str] = []
    for name, required in REQUIRED_PERMISSION_LEVELS.items():
        actual = str(values.get(name) or "").lower()
        if _LEVELS.get(actual, 0) < _LEVELS[required]:
            missing.append(f"{_PERMISSION_LABELS[name]} ({required})")
    if "metadata" in values and _LEVELS.get(str(values.get("metadata")).lower(), 0) < 1:
        missing.append("Metadata (read)")
    return missing


def missing_permissions_message(missing: list[str]) -> str:
    return (
        "The GitHub App installation is missing required permissions: " + ", ".join(missing)
        + ". Update the App installation on GitHub, then verify or reconnect the GitHub Organization "
        "Connection in Factory Settings → Connections."
    )


def validate_installation_details(details: dict[str, Any]) -> None:
    """Refuse a suspended or under-permissioned installation with an operator-readable reason."""
    if details.get("suspended_at"):
        raise GitHubAppError(
            "The GitHub App installation is suspended. Restore it on GitHub, then Verify or Reconnect.",
            status=409,
        )
    permissions = details.get("permissions") if isinstance(details.get("permissions"), dict) else {}
    missing = missing_permission_labels(permissions)
    if missing:
        raise GitHubAppError(missing_permissions_message(missing), status=422)
    if details.get("repository_selection") not in {"all", "selected"}:
        raise GitHubAppError(
            "GitHub did not report the installation's repository selection. Reconnect the GitHub App.",
            status=422,
        )
    if not details.get("installation_account"):
        raise GitHubAppError("GitHub did not report the installation's organization.", status=422)


def exchange_manifest_code(code: str, *, http_client: httpx.Client | None = None) -> ManifestApp:
    """Exchange a GitHub App Manifest temporary code for the App's credentials."""
    if not code or not code.strip():
        raise GitHubAppError("The GitHub App Manifest callback had no code.", status=400)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        response = client.post(
            f"{GITHUB_API}/app-manifests/{httpx.URL('https://x/' + code.strip()).path.rsplit('/', 1)[-1]}/conversions",
            headers={"Accept": ACCEPT, "X-GitHub-Api-Version": API_VERSION},
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in (401, 404, 422):
        raise GitHubAppError("GitHub rejected the expired or invalid App Manifest code.", status=response.status_code)
    if response.status_code not in (200, 201):
        raise GitHubAppError(
            f"GitHub refused the App Manifest conversion (HTTP {response.status_code}).",
            status=response.status_code,
        )
    payload = _body(response)
    app_id = str(payload.get("id") or "")
    pem = str(payload.get("pem") or "")
    slug = str(payload.get("slug") or "")
    client_id = str(payload.get("client_id") or "")
    if not (app_id and pem and slug):
        raise GitHubAppError("GitHub returned incomplete GitHub App credentials.", status=502)
    return ManifestApp(app_id=app_id, slug=slug, private_key=pem, client_id=client_id)


def _mint(
    app: GitHubAppCredentials,
    *,
    permissions: dict[str, str],
    repositories: list[str] | None,
    http_client: httpx.Client | None,
) -> InstallationToken:
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    payload: dict[str, Any] = {"permissions": permissions}
    if repositories is not None:
        payload["repositories"] = repositories
    try:
        response = client.post(
            f"{GITHUB_API}/app/installations/{app.installation_id}/access_tokens",
            headers=_headers(app_jwt(app)),
            json=payload,
        )
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in (401, 403, 404):
        if response.status_code == 404:
            message = (
                "GitHub did not find the App installation. Reconnect the GitHub Organization Connection."
            )
        else:
            message = (
                "GitHub rejected the saved GitHub Organization Connection. "
                "Verify it or reconnect the GitHub App in Factory Settings → Connections."
            )
        raise GitHubAppError(message, status=response.status_code)
    if response.status_code == 422:
        required = ", ".join(
            f"{_PERMISSION_LABELS[name]} ({level})" for name, level in REQUIRED_PERMISSION_LEVELS.items()
        )
        raise GitHubAppError(
            "The GitHub App installation lacks required permissions: " + required + ". Update its permissions "
            "on GitHub, then Verify or Reconnect in Factory Settings → Connections.",
            status=422,
        )
    if response.status_code != 201:
        raise GitHubAppError(
            f"GitHub refused an installation token (HTTP {response.status_code}).",
            status=response.status_code,
        )
    try:
        body = response.json()
    except ValueError:
        raise GitHubAppError("GitHub returned an unreadable installation token response.") from None
    token = str(body.get("token") or "")
    expires_at = str(body.get("expires_at") or "")
    if not token or not expires_at:
        raise GitHubAppError("GitHub returned no installation token.")
    return InstallationToken(token, expires_at)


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
    return _mint(
        app, permissions=SANDBOX_PERMISSIONS, repositories=[parts[1].strip()], http_client=http_client
    )


def mint_runtime_token(
    app: GitHubAppCredentials | None = None,
    *,
    http_client: httpx.Client | None = None,
) -> InstallationToken:
    """Mint an installation token for the Factory Backend's runtime GitHub operations."""
    app = app or credentials()
    if app is None:
        raise GitHubAppError("GitHub Organization Connection is not configured in Factory Settings.", status=409)
    return _mint(app, permissions=RUNTIME_PERMISSIONS, repositories=None, http_client=http_client)


def list_installation_repositories(
    token: str, *, http_client: httpx.Client | None = None
) -> tuple[int, list[dict[str, Any]]]:
    """List every repository the installation can access, anonymously paged by installation token."""
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    repos: list[dict[str, Any]] = []
    total = 0
    try:
        for page in range(1, 21):
            response = client.get(
                f"{GITHUB_API}/installation/repositories",
                headers=_headers(token),
                params={"per_page": 100, "page": page},
            )
            if response.status_code in (401, 403):
                raise GitHubAppError(
                    "GitHub rejected the GitHub App installation token.", status=response.status_code
                )
            if response.status_code != 200:
                raise GitHubAppError(
                    f"GitHub could not list the installation repositories (HTTP {response.status_code}).",
                    status=response.status_code,
                )
            payload = _body(response)
            total = int(payload.get("total_count") or 0)
            rows = payload.get("repositories") or []
            if not isinstance(rows, list):
                break
            repos.extend(item for item in rows if isinstance(item, dict))
            if len(repos) >= total or len(rows) < 100:
                break
    except httpx.HTTPError as exc:
        raise GitHubAppError(f"GitHub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    return total, repos


def revoke_token(token: str, *, http_client: httpx.Client | None = None) -> None:
    """Revoke one installation token; an already-invalid token counts as revoked."""
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        response = client.delete(
            f"{GITHUB_API}/installation/token",
            headers=_headers(token),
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
