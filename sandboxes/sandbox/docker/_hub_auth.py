"""Docker Hub publishing credentials derived from the Docker Connection (ADR 0210).

Docker's registry refuses the device-flow OIDC session directly. Docker CLI's browser login exchanges the
session for a Hub personal access token through the desktop-generate endpoint and stores it for registry
Basic auth; the Factory Host does the same inside the hidden `docker_connection` secret, so publishing needs
no pasted token. The same PAT is exchanged for a short-lived Hub API bearer token when a repository must be
created or made public.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import httpx

from . import _auth
from ._errors import DockerAuthError, DockerUnavailable

AUTO_PAT_URL = "https://hub.docker.com/v2/access-tokens/desktop-generate"
HUB_TOKEN_URL = "https://hub.docker.com/v2/auth/token"


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def issue_hub_pat(access_token: str, *, client: httpx.Client | None = None) -> str:
    """Create a Hub PAT from the device-flow session, as Docker CLI's browser login does."""
    own_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        response = http.post(
            AUTO_PAT_URL,
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise DockerUnavailable(f"Docker Hub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            http.close()
    if response.status_code in {401, 403}:
        raise DockerAuthError(
            "Docker Hub refused to create a publishing token for this sign-in. Sign in with Docker again, then publish."
        )
    if response.status_code != 201:
        raise DockerUnavailable(f"Docker Hub could not create a publishing token (HTTP {response.status_code}).")
    data = _json_object(response).get("data")
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise DockerUnavailable("Docker Hub returned no publishing token.")
    return token


def hub_api_token(username: str, pat: str, *, client: httpx.Client | None = None) -> str:
    """Exchange the stored PAT for a short-lived Docker Hub API bearer token."""
    own_client = client is None
    http = client or httpx.Client(timeout=30)
    try:
        response = http.post(HUB_TOKEN_URL, json={"identifier": username, "secret": pat}, timeout=30)
    except httpx.HTTPError as exc:
        raise DockerUnavailable(f"Docker Hub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            http.close()
    if response.status_code in {401, 403}:
        raise DockerAuthError("Docker Hub rejected the publishing token. Sign in with Docker again, then publish.")
    if response.status_code != 200:
        raise DockerUnavailable(f"Docker Hub could not issue an API token (HTTP {response.status_code}).")
    token = _json_object(response).get("access_token")
    if not isinstance(token, str) or not token:
        raise DockerUnavailable("Docker Hub returned no API token.")
    return token


def ensure_registry_token(
    connection: _auth.DockerConnection, *, client: httpx.Client | None = None
) -> _auth.DockerConnection:
    """Return the connection with a Hub PAT, creating and saving one from the session when absent."""
    if connection.registry_token:
        return connection
    updated = replace(connection, registry_token=issue_hub_pat(_auth.token_source()(), client=client))
    _auth.save_connection(updated)
    return updated


__all__ = ["AUTO_PAT_URL", "HUB_TOKEN_URL", "ensure_registry_token", "hub_api_token", "issue_hub_pat"]
