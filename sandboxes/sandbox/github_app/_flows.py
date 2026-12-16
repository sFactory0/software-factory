"""GitHub App Manifest and installation flows for the per-Factory organization connection."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlsplit

from ._client import (
    GitHubAppCredentials,
    GitHubAppError,
    RUNTIME_PERMISSIONS,
    exchange_manifest_code,
    list_installation_repositories,
    mint_runtime_token,
    validate_installation_details,
    verify_app_identity,
    verify_credentials,
)
from ._connection_store import GitHubConnectionRecord, GitHubConnectionStore, default_connection_store

APP_KEYS = ("github_app_id", "github_app_installation_id", "github_app_private_key")
LEGACY_KEYS = ("gh_token", "gh_org_name", "github_token", "github_org_name")


def _config():
    from sandbox.host_config import HostConfig

    return HostConfig()


def _validate_origin(origin: str | None) -> str:
    clean = (origin or "").strip().rstrip("/")
    if not clean:
        raise GitHubAppError(
            "The Factory needs a public or local address for the GitHub App callback.", status=400
        )
    parsed = urlsplit(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise GitHubAppError("The GitHub App callback origin is invalid.", status=400)
    return clean


def _public_flow(flow: GitHubAppFlow | None) -> dict[str, Any] | None:
    if flow is None:
        return None
    view: dict[str, Any] = {
        "phase": flow.phase,
        "account_type": flow.account_type,
        "organization": flow.organization,
        "expires_at": flow.expires_at,
    }
    if flow.phase == "install" and flow.app_slug:
        view["app_slug"] = flow.app_slug
        view["install_url"] = (
            f"https://github.com/apps/{quote(flow.app_slug)}/installations/new?state={quote(flow.state)}"
        )
    return view


def start_manifest_flow(
    *,
    account_type: str = "organization",
    organization: str | None = None,
    origin: str | None = None,
    return_url: str | None = None,
    store: GitHubConnectionStore | None = None,
) -> dict[str, Any]:
    """Create and persist one pending App Manifest flow, returning the browser form details."""
    store = store or default_connection_store()
    clean_type = (account_type or "organization").strip().lower()
    if clean_type not in {"organization", "user"}:
        raise GitHubAppError("Choose a GitHub account or organization for the App.", status=422)
    clean_org = (organization or "").strip() or None
    if clean_type == "organization":
        if not clean_org:
            raise GitHubAppError("Enter the GitHub organization where the App will be created.", status=422)
        from sandbox.host_config import _validators as validators
        from sandbox.host_config._errors import Rejected

        try:
            clean_org = validators.github_org(clean_org)
        except Rejected as exc:
            raise GitHubAppError(str(exc), status=422) from None
    base = _validate_origin(origin)
    target = (return_url or "").strip()
    if target:
        parsed = urlsplit(target)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise GitHubAppError("The onboarding return URL is invalid.", status=422)
        query = f"?{parsed.query}" if parsed.query else ""
        target = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/settings'}{query}"
    else:
        target = f"{base}/settings?section=connections"
    callback = f"{base}/api/github-app/connection/callback"
    manifest = {
        "name": f"Software Factory ({clean_org or 'personal'})",
        "url": base,
        "redirect_url": callback,
        "description": "Software Factory GitHub Organization Connection for runtime repository access.",
        "public": False,
        "default_permissions": dict(RUNTIME_PERMISSIONS),
        "default_events": [],
        "request_oauth_on_install": False,
        "setup_on_update": False,
    }
    flow = store.create_manifest_flow(clean_type, clean_org, target)
    manifest_url = (
        f"https://github.com/organizations/{quote(clean_org, safe='')}/settings/apps/new"
        if clean_type == "organization"
        else "https://github.com/settings/apps/new"
    )
    return {
        "flow_state": flow.state,
        "manifest": manifest,
        "manifest_url": manifest_url,
        "expires_at": flow.expires_at,
        "callback_url": callback,
    }


def complete_manifest_callback(
    *,
    code: str | None,
    state: str | None,
    store: GitHubConnectionStore | None = None,
) -> dict[str, Any]:
    """Consume a manifest callback, verify the created App, and return the installation URL."""
    store = store or default_connection_store()
    flow = store.consume_flow((state or "").strip(), "manifest")
    if flow is None:
        raise GitHubAppError("The GitHub App setup expired or was already used. Start again.", status=400)
    if not code or not code.strip():
        raise GitHubAppError("GitHub did not return an App Manifest code.", status=400)
    created = exchange_manifest_code(code)
    verified = verify_app_identity(created.app_id, created.private_key)
    slug = verified.get("app_slug") or created.slug
    install_flow = store.create_install_flow(
        account_type=flow.account_type,
        organization=flow.organization,
        return_url=flow.return_url,
        app_id=created.app_id,
        app_slug=slug,
        app_private_key=created.private_key,
    )
    install_url = (
        f"https://github.com/apps/{quote(slug, safe='')}/installations/new?state={quote(install_flow.state, safe='')}"
    )
    return {
        "redirect_url": install_url,
        "return_url": flow.return_url,
        "app_slug": slug,
    }


def _replace_app_credentials(
    *,
    app_id: str,
    installation_id: str,
    private_key: str,
) -> None:
    """Store a verified App triple and remove every legacy runtime token."""
    from sandbox.host_config._errors import Rejected, Unavailable
    from sandbox.host_config import _validators as validators

    config = _config()
    try:
        app_id = validators.github_app_id(app_id)
        installation_id = validators.github_app_installation_id(installation_id)
        private_key = validators.github_app_private_key(private_key)
    except Rejected as exc:
        raise GitHubAppError(str(exc), status=422) from None
    config.purge(APP_KEYS + LEGACY_KEYS)
    try:
        config.save("github_app_id", app_id, verify=False)
        config.save("github_app_private_key", private_key, verify=False)
        config.save("github_app_installation_id", installation_id, verify=False)
    except (Rejected, Unavailable) as exc:
        raise GitHubAppError(str(exc), status=409) from None
    config.purge(LEGACY_KEYS)
    from ._runtime import invalidate_runtime_token

    invalidate_runtime_token()


def _count_repositories(app: GitHubAppCredentials) -> int:
    token = mint_runtime_token(app)
    total, _repos = list_installation_repositories(token.token)
    return total


def _verified_record(
    store: GitHubConnectionStore,
    app: GitHubAppCredentials,
    *,
    expected_organization: str | None = None,
    setup_action: str | None = None,
) -> GitHubConnectionRecord:
    details = verify_credentials(app)
    validate_installation_details(details)
    organization = str(details.get("installation_account") or "").strip()
    if not organization:
        raise GitHubAppError("GitHub did not report the installation organization.", status=422)
    if expected_organization and expected_organization.casefold() != organization.casefold():
        raise GitHubAppError(
            f"The GitHub App was installed on {organization}, not the chosen organization "
            f"{expected_organization}. Start again and choose {expected_organization}.",
            status=422,
        )
    if setup_action == "request":
        raise GitHubAppError(
            "The installation request was sent to the organization owner for approval. "
            "Install or approve the App, then Verify the connection.",
            status=409,
        )
    app_slug = str(details.get("app_slug") or "").strip()
    if not app_slug:
        raise GitHubAppError("GitHub did not report the GitHub App slug.", status=422)
    repositories_count = _count_repositories(app)
    return store.save_connection(
        organization=organization,
        app_id=app.app_id,
        app_slug=app_slug,
        installation_id=app.installation_id,
        repository_selection=str(details.get("repository_selection") or ""),
        permissions={str(k): str(v) for k, v in (details.get("permissions") or {}).items()},
        repositories_count=repositories_count,
    )


def complete_install_callback(
    *,
    installation_id: str | None,
    state: str | None,
    setup_action: str | None = None,
    store: GitHubConnectionStore | None = None,
) -> dict[str, Any]:
    """Verify an installation callback, save App credentials and connection state, and redirect."""
    store = store or default_connection_store()
    flow = store.consume_flow((state or "").strip(), "install")
    if flow is None:
        raise GitHubAppError("The GitHub App installation expired or was already used. Start again.", status=400)
    clean_install = (installation_id or "").strip()
    if not clean_install or not clean_install.isdigit():
        raise GitHubAppError("GitHub did not return an App installation ID.", status=400)
    if not flow.app_id or not flow.app_private_key or not flow.app_slug:
        raise GitHubAppError("The pending GitHub App setup is incomplete. Start again.", status=400)
    app = GitHubAppCredentials(flow.app_id, clean_install, flow.app_private_key)
    record = _verified_record(
        store, app, expected_organization=flow.organization, setup_action=setup_action
    )
    _replace_app_credentials(
        app_id=flow.app_id,
        installation_id=clean_install,
        private_key=flow.app_private_key,
    )
    return {
        "connection": record.public(),
        "return_url": flow.return_url,
    }


