"""Resolve the environment image digest from GHCR or the configured Docker Hub mirror.

Docker Cloud refuses an inline ``ghcr.io`` image reference; a Docker Hub mirror is
therefore the backend's usable artifact. The mirror is content-identical and keeps
the same fingerprint tag (ADR 0210).
"""

from __future__ import annotations

import httpx

from sandbox.openshell._registry import RegistryError, published_digest as ghcr_digest

DOCKER_HUB = "docker.io"
_DOCKER_HUB_REGISTRY = "registry-1.docker.io"
_DOCKER_HUB_SERVICE = "registry.docker.io"
_DOCKER_HUB_AUTH = "https://auth.docker.io/token"
_MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)


def is_docker_hub(repository: str) -> bool:
    return repository == DOCKER_HUB or repository.startswith(f"{DOCKER_HUB}/")


def published_digest(repository: str, tag: str, *, http_client: httpx.Client | None = None) -> str | None:
    """The digest a public Docker Hub tag names, or None when the tag is not published."""
    if not is_docker_hub(repository):
        return ghcr_digest(repository, tag, http_client=http_client)
    path = repository.removeprefix(f"{DOCKER_HUB}/").strip("/")
    if not path or path.count("/") != 1:
        raise RegistryError(f"'{repository}' is not a Docker Hub repository reference.")
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        token_response = client.get(
            _DOCKER_HUB_AUTH,
            params={"service": _DOCKER_HUB_SERVICE, "scope": f"repository:{path}:pull"},
            timeout=30,
        )
        if token_response.status_code in {401, 403, 404}:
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
            f"https://{_DOCKER_HUB_REGISTRY}/v2/{path}/manifests/{tag}",
            headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RegistryError(f"Docker Hub could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in {401, 403, 404}:
        return None
    if response.status_code != 200:
        raise RegistryError(f"Docker Hub answered HTTP {response.status_code} for {repository}:{tag}.")
    digest = response.headers.get("Docker-Content-Digest", "")
    if not digest.startswith("sha256:"):
        raise RegistryError(f"Docker Hub did not report a digest for {repository}:{tag}.")
    return digest


__all__ = ["DOCKER_HUB", "is_docker_hub", "published_digest"]
