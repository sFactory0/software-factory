"""Docker Hub repository upkeep for the sandbox image publication (ADR 0210).

The publication copies one image into a repository the signed-in account owns. Docker Cloud pulls
the repository anonymously, so the repository must be public; this module creates it when it is
missing and makes it public when it is private. Every request carries the Host-held Docker session
as a bearer token, and no failure message echoes a response body.
"""

from __future__ import annotations

import httpx

from ._errors import DockerAuthError, DockerError

HUB_API = "https://hub.docker.com"
DESCRIPTION = "Development Sandbox environment image for Docker Cloud Sandboxes, published by a Factory Host."
_TIMEOUT = 30


def _repository_url(namespace: str, name: str) -> str:
    return f"{HUB_API}/v2/namespaces/{namespace}/repositories/{name}/"


def ensure_public_repository(namespace: str, name: str, token: str, *, client: httpx.Client) -> None:
    """Create `namespace/name` when it is missing, and make it public when it is private."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    url = _repository_url(namespace, name)
    current = client.get(url, headers=headers, timeout=_TIMEOUT)
    if current.status_code == 404:
        created = client.post(
            f"{HUB_API}/v2/namespaces/{namespace}/repositories/",
            headers=headers,
            json={"namespace": namespace, "name": name, "is_private": False, "description": DESCRIPTION},
            timeout=_TIMEOUT,
        )
        if created.status_code not in {200, 201}:
            raise _refused("create", created.status_code)
        return
    if current.status_code != 200:
        raise _refused("read", current.status_code)
    if _is_public(current):
        return
    patched = client.patch(url, headers=headers, json={"is_private": False}, timeout=_TIMEOUT)
    if patched.status_code != 200:
        raise _refused("make public", patched.status_code)


def _is_public(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("is_private") is False


def _refused(action: str, status: int) -> DockerError:
    if status in {401, 403}:
        return DockerAuthError(
            f"Docker Hub refused to {action} the image repository for this sign-in (HTTP {status}). "
            "Check that the account can manage its own repositories, then sign in with Docker again."
        )
    return DockerError(f"Docker Hub refused to {action} the image repository (HTTP {status}).", status=status)
