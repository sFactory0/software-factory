"""Resolve a published Docker Hub image tag to the digest a launch pulls (ADR 0221).

The Environment Image workflow builds and pushes each image ahead of use. A
launch never builds: it asks public Docker Hub, anonymously, which digest the
tag for its fingerprint names, and pins the pull to that digest.
"""

from __future__ import annotations

import httpx

from ._dockerfile import DOCKER_HUB

REGISTRY_HOST = "registry-1.docker.io"
REGISTRY_SERVICE = "registry.docker.io"
AUTH_URL = "https://auth.docker.io/token"
_MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
# Docker Hub answers a missing repository or tag anonymously with these statuses, so they mean
# "not available to a public pull", not a fault.
_NOT_PUBLIC_STATUSES = frozenset({401, 403, 404})


class RegistryError(RuntimeError):
    """The registry could not answer. The message is safe to show the operator."""


def is_docker_hub(repository: str) -> bool:
    return repository == DOCKER_HUB or repository.startswith(f"{DOCKER_HUB}/")


def published_digest(repository: str, tag: str, *, http_client: httpx.Client | None = None) -> str | None:
    """The digest a public Docker Hub tag names, or None when the tag is not published.

    Raises RegistryError for any other failure, so a network or registry fault is never reported
    as a missing image.
    """
    if not is_docker_hub(repository):
        raise RegistryError(f"'{repository}' is not a Docker Hub repository reference.")
    path = repository.removeprefix(f"{DOCKER_HUB}/").strip("/")
    if not path or path.count("/") != 1:
        raise RegistryError(f"'{repository}' is not a Docker Hub repository reference.")
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        token_response = client.get(
            AUTH_URL,
            params={"service": REGISTRY_SERVICE, "scope": f"repository:{path}:pull"},
            timeout=30,
        )
        if token_response.status_code in _NOT_PUBLIC_STATUSES:
            return None
        if token_response.status_code != 200:
            raise RegistryError(f"Docker Hub refused an anonymous read token (HTTP {token_response.status_code}).")
        try:
            token = token_response.json().get("token")
        except ValueError:
            token = None
        if not token:
            raise RegistryError("Docker Hub returned no anonymous read token.")
        response = client.head(
            f"https://{REGISTRY_HOST}/v2/{path}/manifests/{tag}",
            headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RegistryError(f"Docker Hub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in _NOT_PUBLIC_STATUSES:
        return None
    if response.status_code != 200:
        raise RegistryError(f"Docker Hub answered HTTP {response.status_code} for {repository}:{tag}.")
    digest = response.headers.get("Docker-Content-Digest", "")
    if not digest.startswith("sha256:"):
        raise RegistryError(f"Docker Hub did not report a digest for {repository}:{tag}.")
    return digest


__all__ = ["DOCKER_HUB", "RegistryError", "is_docker_hub", "published_digest"]
