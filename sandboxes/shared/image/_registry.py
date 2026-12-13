"""Resolve a published GHCR image tag to the digest a launch pulls (ADR 0192, ADR 0201).

The Environment Image workflow builds and pushes each image ahead of use. A
launch never builds: it asks the public GHCR registry, anonymously, which
digest the tag for its fingerprint names, and pins the pull to that digest.
"""

from __future__ import annotations

import httpx

GHCR_REGISTRY = "ghcr.io"
_MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
# GHCR refuses an anonymous request for a missing or private package with these statuses, at the
# token step or at the manifest step, so they mean "not available to a public pull", not a fault.
_NOT_PUBLIC_STATUSES = frozenset({401, 403, 404})


class RegistryError(RuntimeError):
    """The registry could not answer. The message is safe to show the operator."""


def published_digest(repository: str, tag: str, *, http_client: httpx.Client | None = None) -> str | None:
    """The manifest digest a public GHCR tag names, or None when the tag is not published.

    Raises RegistryError for any other failure, so a network or registry fault is never reported
    as a missing image.
    """
    prefix = f"{GHCR_REGISTRY}/"
    if not repository.startswith(prefix) or repository.count("/") != 2:
        raise RegistryError(f"'{repository}' is not a GHCR repository reference.")
    path = repository[len(prefix):]
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=30)
    try:
        token_response = client.get(
            f"https://{GHCR_REGISTRY}/token",
            params={"scope": f"repository:{path}:pull", "service": GHCR_REGISTRY},
            timeout=30,
        )
        if token_response.status_code in _NOT_PUBLIC_STATUSES:
            # Observed on GHCR: an anonymous token for a missing or private package is refused here (HTTP 403).
            return None
        if token_response.status_code != 200:
            raise RegistryError(f"GHCR refused an anonymous read token (HTTP {token_response.status_code}).")
        try:
            token = token_response.json().get("token")
        except ValueError:
            token = None
        if not token:
            raise RegistryError("GHCR returned no anonymous read token.")
        response = client.head(
            f"https://{GHCR_REGISTRY}/v2/{path}/manifests/{tag}",
            headers={"Authorization": f"Bearer {token}", "Accept": _MANIFEST_ACCEPT},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RegistryError(f"GHCR could not be reached ({exc.__class__.__name__}).") from None
    finally:
        if own_client:
            client.close()
    if response.status_code in _NOT_PUBLIC_STATUSES:
        return None
    if response.status_code != 200:
        raise RegistryError(f"GHCR answered HTTP {response.status_code} for {repository}:{tag}.")
    digest = response.headers.get("Docker-Content-Digest", "")
    if not digest.startswith("sha256:"):
        raise RegistryError(f"GHCR did not report a digest for {repository}:{tag}.")
    return digest
