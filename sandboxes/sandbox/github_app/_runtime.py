"""The per-Factory GitHub Organization Connection status and runtime token provider.

The App Manifest flow lives in ``_flows``. The App private key stays in Host
Configuration. Runtime operations use one installation token for the App's
installation, cached only until near expiry. Once a connection is verified the
legacy runtime GitHub token is removed and is never used as a fallback.
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import threading
import time
from typing import Any

from ._client import (
    GitHubAppCredentials,
    GitHubAppError,
    InstallationToken,
    credentials,
    mint_runtime_token,
    missing_permission_labels,
    missing_permissions_message,
)
from ._connection_store import GitHubConnectionStore, default_connection_store
from ._flows import (
    APP_KEYS,
    LEGACY_KEYS,
    _public_flow,
    _replace_app_credentials,
    _verified_record,
    complete_install_callback,
    complete_manifest_callback,
    start_manifest_flow,
)

_APP_KEYS = APP_KEYS
_LEGACY_KEYS = LEGACY_KEYS
_token_lock = threading.RLock()
_token_cache: dict[tuple[str, str, str], InstallationToken] = {}


def _config():
    from sandbox.host_config import HostConfig

    return HostConfig()


def _app_views(config) -> dict[str, Any]:
    return {
        "settings": [config.view("github_app_id"), config.view("github_app_installation_id")],
        "private_key": config.view("github_app_private_key"),
    }


def connection_status(store: GitHubConnectionStore | None = None) -> dict[str, Any]:
    """The operator-facing connection state; no private key, token, or flow secret is returned."""
    store = store or default_connection_store()
    config = _config()
    creds = credentials()
    record = store.connection()
    pending = store.pending_flow()
    missing = (
        missing_permission_labels(record.permissions)
        if record is not None and record.status == "connected"
        else []
    )
    if record is not None:
        state = record.status
        error = record.error
    elif creds is not None:
        state = "error"
        error = "Saved GitHub App credentials are not verified. Verify or reconnect the connection."
    elif pending is not None:
        state = "pending_manifest" if pending.phase == "manifest" else "pending_install"
        error = None
    else:
        state = "not_connected"
        error = None
    if missing:
        state = "error"
        error = missing_permissions_message(missing)
    configured = bool(creds) and record is not None and record.status == "connected" and not missing
    connection = (
        record.public()
        if record is not None
        else {
            "state": state,
            "organization": pending.organization if pending else None,
            "app_id": None,
            "app_slug": pending.app_slug if pending else None,
            "installation_id": None,
            "repository_selection": None,
            "permissions": {},
            "repositories_count": None,
            "verified_at": None,
            "error": error,
            "updated_at": None,
        }
    )
    connection["state"] = state
    if error:
        connection["error"] = error
    if record is not None and record.status == "connected" and creds is None:
        state = "error"
        error = (
            "GitHub Organization Connection credentials are missing. Reconnect the GitHub App in "
            "Factory Settings → Connections."
        )
        connection["state"] = state
        connection["error"] = error
    from sandbox.github_app._launch import default_github_launch_store

    return {
        "configured": configured,
        "state": state,
        "connection": connection,
        "pending_flow": _public_flow(pending),
        "pending_cleanup": default_github_launch_store().pending_cleanup(),
        "error": error,
        **_app_views(config),
    }


def save_app_credentials(
    *,
    app_id: str,
    installation_id: str,
    private_key: str,
    store: GitHubConnectionStore | None = None,
) -> dict[str, Any]:
    """Verify and save manually supplied App credentials (import/recovery path)."""
    store = store or default_connection_store()
    from sandbox.host_config._errors import Rejected
    from sandbox.host_config import _validators as validators

    try:
        clean_app = validators.github_app_id(app_id or "")
        clean_install = validators.github_app_installation_id(installation_id or "")
        clean_key = validators.github_app_private_key(private_key or "")
    except Rejected as exc:
        raise GitHubAppError(str(exc), status=422) from None
    app = GitHubAppCredentials(clean_app, clean_install, clean_key)
    record = _verified_record(store, app)
    _replace_app_credentials(app_id=clean_app, installation_id=clean_install, private_key=clean_key)
    return {"configured": True, **connection_status(store), "connection": record.public()}


def verify_connection(store: GitHubConnectionStore | None = None) -> dict[str, Any]:
    """Re-check the saved connection with GitHub and refresh its public metadata."""
    store = store or default_connection_store()
    app = credentials()
    if app is None:
        raise GitHubAppError("GitHub Organization Connection is not configured.", status=409)
    try:
        record = _verified_record(store, app)
    except GitHubAppError as exc:
        store.mark_error(str(exc))
        raise
    invalidate_runtime_token()
    from sandbox.host_config import HostConfig

    HostConfig().purge(_LEGACY_KEYS)
    return {"configured": True, **connection_status(store), "connection": record.public()}


def remove_connection(store: GitHubConnectionStore | None = None) -> dict[str, Any]:
    """Delete the saved App credentials, connection metadata, and pending flows."""
    store = store or default_connection_store()
    config = _config()
    removed: dict[str, bool] = {}
    for key in reversed(_APP_KEYS):
        try:
            removed[key] = config.remove(key)
        except KeyError:
            removed[key] = False
    config.purge(_LEGACY_KEYS)
    cleared = store.clear()
    invalidate_runtime_token()
    return {"removed": any(removed.values()) or cleared, "keys": removed}


# -- runtime token provider ----------------------------------------------------------------------------------
def invalidate_runtime_token() -> None:
    with _token_lock:
        _token_cache.clear()


def _cache_key(app: GitHubAppCredentials) -> tuple[str, str, str]:
    digest = hashlib.sha256(app.private_key.encode("utf-8")).hexdigest()
    return (app.app_id, app.installation_id, digest)


def _token_valid(token: InstallationToken, *, now: float | None = None) -> bool:
    try:
        expires = datetime.fromisoformat(token.expires_at.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires.timestamp() > (now if now is not None else time.time()) + 120


def _cached_runtime_token(app: GitHubAppCredentials) -> InstallationToken:
    key = _cache_key(app)
    with _token_lock:
        cached = _token_cache.get(key)
        if cached is not None and _token_valid(cached):
            return cached
    token = mint_runtime_token(app)
    with _token_lock:
        _token_cache[key] = token
    return token


def _ensure_record(store: GitHubConnectionStore, app: GitHubAppCredentials) -> GitHubConnectionRecord:
    record = store.connection()
    if record is None:
        record = _verified_record(store, app)
    return record


def connection_ready() -> bool:
    """Whether a verified GitHub Organization Connection is available, without network calls."""
    try:
        if credentials() is None:
            return False
        record = default_connection_store().connection()
        return (
            record is not None
            and record.status == "connected"
            and not missing_permission_labels(record.permissions)
        )
    except Exception:  # noqa: BLE001 - a broken store is not a connected GitHub account
        return False


def launch_connection_error(store: GitHubConnectionStore | None = None) -> str | None:
    """Why this Factory cannot issue a Launch Capability, or None when its connection is ready."""
    store = store or default_connection_store()
    record = store.connection()
    if record is None:
        return (
            "GitHub App credentials are saved, but the GitHub Organization Connection is not verified. "
            "Verify or reconnect the GitHub Organization Connection in Factory Settings → Connections."
        )
    if record.status != "connected":
        return record.error or (
            "The GitHub Organization Connection needs attention. "
            "Verify or reconnect the GitHub Organization Connection in Factory Settings → Connections."
        )
    missing = missing_permission_labels(record.permissions)
    if missing:
        return missing_permissions_message(missing)
    return None


def runtime_installation_token() -> InstallationToken | None:
    """The current runtime installation token, or None when no App is connected.

    Once an App is configured, failures never fall back to a PAT; they raise a
    clear reconnect/permission error and record the connection error.
    """
    store = default_connection_store()
    record = store.connection()
    app = credentials()
    if app is None:
        if record is not None and record.status == "connected":
            raise GitHubAppError(
                "GitHub Organization Connection credentials are missing. Reconnect the GitHub App in "
                "Factory Settings → Connections.",
                status=409,
            )
        return None
    try:
        record = _ensure_record(store, app)
        if record.status != "connected":
            raise GitHubAppError(
                record.error
                or "GitHub Organization Connection needs attention. Reconnect the GitHub App in "
                "Factory Settings → Connections.",
                status=409,
            )
        return _cached_runtime_token(app)
    except GitHubAppError as exc:
        if store.connection() is not None:
            store.mark_error(str(exc))
        raise


def runtime_token_or_none() -> str | None:
    token = runtime_installation_token()
    return token.token if token is not None else None


def connected_organization() -> str | None:
    store = default_connection_store()
    record = store.connection()
    app = credentials()
    if app is not None and record is None:
        try:
            record = _ensure_record(store, app)
        except GitHubAppError:
            return None
    return record.organization if record is not None else None


__all__ = [
    "REQUIRED_PERMISSION_LEVELS",
    "complete_install_callback",
    "complete_manifest_callback",
    "connected_organization",
    "connection_ready",
    "connection_status",
    "invalidate_runtime_token",
    "launch_connection_error",
    "remove_connection",
    "runtime_installation_token",
    "runtime_token_or_none",
    "save_app_credentials",
    "start_manifest_flow",
    "verify_connection",
]
