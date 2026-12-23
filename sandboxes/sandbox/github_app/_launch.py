"""Launch-scoped repository access through a GitHub App capability (ADR 0202).

The sandbox never receives the App private key or a long-lived GitHub token.
It receives a capability that names one launch and one repository; the Git
credential helper exchanges it for an installation token when Git asks. The
capability dies when the launch ends, and every token minted through it is
revoked at the same time.
"""

from __future__ import annotations

import logging
import os

from ._client import GitHubAppError, credentials, mint_repository_token, revoke_token
from ._store import GitHubLaunchStore, LaunchCredential, default_github_launch_store

TOKEN_PATH = "/api/device-access/github-token"
logger = logging.getLogger(__name__)


def prune_spent_records(repo_store: GitHubLaunchStore) -> None:
    """Delete spent launch rows (ADR 0202). A cleanup failure is logged and never blocks a revocation or startup."""
    try:
        repo_store.prune()
    except Exception:  # noqa: BLE001 - cleanup must not stop a revocation or the backend from starting
        logger.warning("GitHub launch record cleanup failed", exc_info=True)


class CapabilityError(GitHubAppError):
    """The sandbox presented an invalid, expired, or revoked Launch Capability."""


def token_endpoint(origin: str) -> str:
    """The endpoint the sandbox's Git helper posts its capability to."""
    return f"{origin.rstrip('/')}{TOKEN_PATH}"


def issue_for_launch(
    repository: str | None,
    sandbox_id: str,
    *,
    origin: str | None = None,
    store: GitHubLaunchStore | None = None,
    config: dict[str, str] | None = None,
    backend: str = "openshell",
) -> dict[str, str]:
    """Return the launch variables that give one sandbox access to one repository.

    No App configured means no access variable: a public repository still works, while a private
    one fails at checkout with GitHub's error. Once an App is configured, a launch that cannot
    mint a capability fails closed.
    """
    if not repository:
        return {}
    if credentials() is None:
        return {}
    endpoint = origin or _factory_origin(config)
    if not endpoint:
        raise GitHubAppError(
            "GitHub App access is configured, but the Factory has no public URL the sandbox can reach. "
            "Set FACTORY_PUBLIC_URL or APPS_BASE_DOMAIN."
        )
    if os.environ.get("FACTORY_BACKEND_LOCAL") != "1":
        issued = _remote_issue(endpoint, repository, sandbox_id, config, backend=backend)
        if not issued:
            raise GitHubAppError(
                "The Factory Backend could not issue repository access for this launch. "
                "Check the GitHub App settings and that the Factory is reachable."
            )
        return issued
    from ._runtime import launch_connection_error

    problem = launch_connection_error()
    if problem:
        raise GitHubAppError(problem, status=409)
    credential_id, secret = (store or default_github_launch_store()).issue(
        repository, sandbox_id, backend=backend
    )
    return {
        "FACTORY_GITHUB_TOKEN_URL": token_endpoint(endpoint),
        "FACTORY_GITHUB_CAPABILITY": f"{credential_id}.{secret}",
    }


def exchange(
    capability: str,
    *,
    store: GitHubLaunchStore | None = None,
) -> tuple[str, str]:
    """Resolve a capability to a fresh installation token and record it for cleanup."""
    credential_id, separator, secret = (capability or "").partition(".")
    if not separator or not credential_id or not secret:
        raise CapabilityError("The GitHub access capability is invalid or expired.", status=401)
    repo_store = store or default_github_launch_store()
    scope = repo_store.authorize(credential_id, secret)
    if scope is None:
        raise CapabilityError("The GitHub access capability is invalid or expired.", status=401)
    token = mint_repository_token(scope.repository)
    repo_store.record_token(scope.id, token.token, token.expires_at)
    return token.token, token.expires_at


def revoke_launch(
    sandbox_id: str,
    *,
    store: GitHubLaunchStore | None = None,
) -> dict[str, object]:
    """Disable a launch's capability and revoke every token it minted.

    A GitHub failure is never hidden: the credential is marked `cleanup_pending` and the
    message says access remains valid until revocation succeeds or the token expires.
    Expired and retired token rows are pruned first, so an expired token is never sent to GitHub.
    """
    if store is None and os.environ.get("FACTORY_BACKEND_LOCAL") != "1":
        return _remote_revoke(sandbox_id)
    repo_store = store or default_github_launch_store()
    prune_spent_records(repo_store)
    credentials_for_launch = repo_store.for_sandbox(sandbox_id)
    revoked = 0
    pending = 0
    errors: list[str] = []
    for credential in credentials_for_launch:
        repo_store.revoke(credential.id)
        failure = _revoke_tokens(repo_store, credential)
        if failure:
            pending += 1
            repo_store.set_cleanup_pending(credential.id, True)
            errors.append(failure)
        else:
            revoked += 1
            repo_store.set_cleanup_pending(credential.id, False)
    return {
        "credentials": len(credentials_for_launch),
        "revoked": revoked,
        "pending": pending,
        "error": " ".join(errors) if errors else None,
    }


def _revoke_tokens(repo_store: GitHubLaunchStore, credential: LaunchCredential) -> str | None:
    """Attempt every outstanding token, then report any that still need revocation."""
    failure: str | None = None
    for token in repo_store.outstanding_tokens(credential.id):
        try:
            revoke_token(token)
        except GitHubAppError as exc:
            failure = str(exc)
            continue
        repo_store.delete_token(credential.id, token)
    if failure is None:
        return None
    return (
        f"GitHub access for {credential.repository} is still valid until the token expires "
        f"or revocation succeeds: {failure}"
    )


def _remote_revoke(sandbox_id: str) -> dict[str, object]:
    """Revoke through the Factory Backend when a CLI terminates a sandbox off the host."""
    import base64

    import httpx

    endpoint = _factory_origin()
    username = (os.environ.get("WEB_UI_USERNAME") or "").strip()
    password = (os.environ.get("WEB_UI_PASSWORD") or "").strip()
    if not endpoint or not username or not password:
        return {
            "credentials": 0,
            "revoked": 0,
            "pending": 1,
            "error": "Factory could not be reached to revoke GitHub access; it expires with the launch capability.",
        }
    auth = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    try:
        with httpx.Client(timeout=20) as client:
            response = client.post(
                f"{endpoint.rstrip('/')}/api/github-app/launches/{sandbox_id}/revoke",
                headers={"Authorization": f"Basic {auth}"},
            )
    except httpx.HTTPError as exc:
        return {
            "credentials": 0,
            "revoked": 0,
            "pending": 1,
            "error": f"GitHub access cleanup could not reach the Factory ({exc.__class__.__name__}).",
        }
    if response.status_code != 200:
        return {
            "credentials": 0,
            "revoked": 0,
            "pending": 1,
            "error": f"GitHub access cleanup was refused by the Factory (HTTP {response.status_code}).",
        }
    try:
        return response.json()
    except ValueError:
        return {"credentials": 0, "revoked": 0, "pending": 1, "error": "GitHub access cleanup returned no result."}


def _factory_origin(config: dict[str, str] | None = None) -> str:
    """The Factory API origin a sandbox posts its capability to (ADR 0200, ADR 0202).

    An explicit public tunnel (`FACTORY_PUBLIC_URL`) wins. Otherwise the host API origin for the App Base
    Domain is used. The bare apex is never a token endpoint: it is the Vercel dashboard behind Basic auth,
    which answers 401 before the token service runs, so `public_origin()`'s apex fallback is not used here.
    """
    if (os.environ.get("FACTORY_PUBLIC_URL") or "").strip():
        from sandbox.trusted_devices._bundle import public_origin

        origin = public_origin()
        if origin:
            return origin
    from sandbox.config import resolve_factory_endpoint

    return resolve_factory_endpoint(config or {})


def _remote_issue(
    endpoint: str, repository: str, sandbox_id: str, config: dict[str, str] | None, *, backend: str = "openshell"
) -> dict[str, str] | None:
    import base64
    import json

    import httpx

    values = {**os.environ, **(config or {})}
    username = (values.get("WEB_UI_USERNAME") or "").strip()
    password = (values.get("WEB_UI_PASSWORD") or "").strip()
    if not username or not password:
        return None
    auth = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post(
                f"{endpoint.rstrip('/')}/api/github-app/launch-credentials",
                headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
                content=json.dumps({"repository": repository, "sandbox_id": sandbox_id, "backend": backend}),
            )
    except httpx.HTTPError:
        return None
    if response.status_code != 201:
        detail = _response_detail(response)
        if detail:
            raise GitHubAppError(detail, status=response.status_code)
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    url = str(body.get("url") or "")
    capability = str(body.get("capability") or "")
    if not url or not capability:
        return None
    return {
        "FACTORY_GITHUB_TOKEN_URL": url,
        "FACTORY_GITHUB_CAPABILITY": capability,
    }


def _response_detail(response) -> str:
    """A bounded single-line error detail from a JSON error response, or empty text."""
    try:
        body = response.json()
    except ValueError:
        return ""
    detail = str(body.get("detail") or "") if isinstance(body, dict) else ""
    return " ".join(detail.split())[:500]
