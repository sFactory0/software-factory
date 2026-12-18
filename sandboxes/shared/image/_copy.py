"""Copy one published image between OCI registries by digest, never by building it (ADR 0210).

The Factory Host reads the public GHCR manifest anonymously and writes the same manifest bytes to
the destination, so the destination digest equals the source digest. Blobs stream from source to
destination without touching disk; the destination registry verifies each blob's digest on upload,
and the caller compares the final digest before it trusts the copy.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urljoin

import httpx

from ._registry import _MANIFEST_ACCEPT, RegistryError

MANIFEST_ACCEPT = _MANIFEST_ACCEPT
_TOKEN_TIMEOUT = 30
_READ_TIMEOUT = httpx.Timeout(60.0, connect=30.0)
# A layer streams in one request, so only the connection and first byte are bounded tightly.
_UPLOAD_TIMEOUT = httpx.Timeout(600.0, connect=30.0)

Progress = Callable[[str], None]


class CopyError(RegistryError):
    """A registry refused or answered unexpectedly. The message is safe to show the operator."""


@dataclass(frozen=True)
class Endpoint:
    """One registry host, the token service that authorises it, and the service name it asks for."""

    host: str
    token_url: str
    service: str


GHCR = Endpoint("ghcr.io", "https://ghcr.io/token", "ghcr.io")
DOCKER_HUB = Endpoint("registry-1.docker.io", "https://auth.docker.io/token", "registry.docker.io")


def _jwt_claims(token: str) -> dict[str, Any]:
    """Unverified claims, used only to read the granted actions; the token is never logged."""
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:  # noqa: BLE001 - an opaque token has no claims to read
        return {}
    return data if isinstance(data, dict) else {}


def granted_actions(token: str, path: str) -> frozenset[str] | None:
    """The actions the token grants on one repository, or None when the token carries no access claim."""
    access = _jwt_claims(token).get("access")
    if not isinstance(access, list):
        return None
    for grant in access:
        if isinstance(grant, dict) and grant.get("type") == "repository" and grant.get("name") == path:
            return frozenset(str(action) for action in grant.get("actions") or [])
    return frozenset()


class Registry:
    """A registry session for one repository path, carrying one bearer token for its requests."""

    def __init__(self, endpoint: Endpoint, client: httpx.Client, token: str) -> None:
        self.endpoint = endpoint
        self._client = client
        self._token = token

    def _url(self, path: str) -> str:
        return f"https://{self.endpoint.host}/v2/{path}"

    def _headers(self, **extra: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", **extra}

    def granted(self, path: str) -> frozenset[str] | None:
        """What this session's token may do on `path`, or None when the token states no grant."""
        return granted_actions(self._token, path)

    def manifest(self, path: str, reference: str) -> tuple[bytes, str, str]:
        """The manifest bytes, their media type, and their digest, verified against the declared digest."""
        response = self._client.get(
            self._url(f"{path}/manifests/{reference}"),
            headers=self._headers(Accept=MANIFEST_ACCEPT),
            timeout=_READ_TIMEOUT,
        )
        if response.status_code != 200:
            raise CopyError(f"{self.endpoint.host} did not return {path}:{reference} (HTTP {response.status_code}).")
        body = response.content
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        declared = response.headers.get("Docker-Content-Digest", "")
        if (declared and declared != digest) or (reference.startswith("sha256:") and reference != digest):
            raise CopyError(f"{self.endpoint.host} returned a manifest whose digest does not match {path}.")
        media_type = str(_parse(body).get("mediaType") or response.headers.get("Content-Type", "").split(";")[0])
        return body, media_type, digest

    def has_blob(self, path: str, digest: str) -> bool:
        response = self._client.head(self._url(f"{path}/blobs/{digest}"), headers=self._headers(), timeout=_READ_TIMEOUT)
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        raise CopyError(f"{self.endpoint.host} could not check a layer of {path} (HTTP {response.status_code}).")

    @contextmanager
    def stream_blob(self, path: str, digest: str) -> Iterator[httpx.Response]:
        with self._client.stream(
            "GET", self._url(f"{path}/blobs/{digest}"), headers=self._headers(), timeout=_UPLOAD_TIMEOUT
        ) as response:
            if response.status_code != 200:
                raise CopyError(f"{self.endpoint.host} did not return a layer of {path} (HTTP {response.status_code}).")
            yield response

    def write_blob(self, path: str, digest: str, chunks: Iterator[bytes], size: int) -> None:
        """Monolithic upload: one POST for an upload location, then one PUT that streams the layer."""
        start = self._client.post(self._url(f"{path}/blobs/uploads/"), headers=self._headers(), timeout=_READ_TIMEOUT)
        location = start.headers.get("Location", "")
        if start.status_code != 202 or not location:
            raise CopyError(f"{self.endpoint.host} refused a layer upload for {path} (HTTP {start.status_code}).")
        target = urljoin(f"https://{self.endpoint.host}", location)
        target += ("&" if "?" in target else "?") + urlencode({"digest": digest})
        headers = self._headers(**{"Content-Type": "application/octet-stream"})
        if size > 0:
            headers["Content-Length"] = str(size)
        response = self._client.put(target, content=chunks, headers=headers, timeout=_UPLOAD_TIMEOUT)
        if response.status_code != 201:
            raise CopyError(f"{self.endpoint.host} refused a layer of {path} (HTTP {response.status_code}).")

    def put_manifest(self, path: str, reference: str, body: bytes, media_type: str) -> None:
        response = self._client.put(
            self._url(f"{path}/manifests/{reference}"),
            content=body,
            headers=self._headers(**{"Content-Type": media_type or MANIFEST_ACCEPT.split(",")[0]}),
            timeout=_READ_TIMEOUT,
        )
        if response.status_code not in {200, 201}:
            raise CopyError(f"{self.endpoint.host} refused the manifest for {path} (HTTP {response.status_code}).")


def open_registry(
    endpoint: Endpoint,
    path: str,
    *,
    actions: str,
    client: httpx.Client,
    bearer: str | None = None,
    basic_auth: tuple[str, str] | None = None,
) -> Registry:
    """Exchange for a token that grants `actions` on `path`; anonymous unless credentials are given."""
    headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
    response = client.get(
        endpoint.token_url,
        params={"service": endpoint.service, "scope": f"repository:{path}:{actions}"},
        headers=headers,
        auth=basic_auth,
        timeout=_TOKEN_TIMEOUT,
    )
    if response.status_code in {401, 403}:
        raise CopyError(f"{endpoint.host} did not grant {actions} access to {path} (HTTP {response.status_code}).")
    if response.status_code != 200:
        raise CopyError(f"{endpoint.host} refused a token for {path} (HTTP {response.status_code}).")
    try:
        grant = response.json()
    except ValueError:
        grant = {}
    token = grant.get("token") or grant.get("access_token") if isinstance(grant, dict) else None
    if not token:
        raise CopyError(f"{endpoint.host} returned no token for {path}.")
    return Registry(endpoint, client, str(token))


def copy_image(
    source: Registry,
    source_path: str,
    reference: str,
    destination: Registry,
    destination_path: str,
    tag: str,
    *,
    progress: Progress | None = None,
) -> str:
    """Copy `reference` and everything it names, then tag it on the destination; returns the source digest."""
    body, media_type, digest = source.manifest(source_path, reference)
    counts = {"copied": 0, "present": 0}
    _copy_manifest(source, source_path, destination, destination_path, body, media_type, digest, set(), counts, progress)
    destination.put_manifest(destination_path, tag, body, media_type)
    if progress is not None:
        progress(f"Copied {counts['copied']} layers; {counts['present']} were already on Docker Hub.")
    return digest


def _copy_manifest(
    source: Registry,
    source_path: str,
    destination: Registry,
    destination_path: str,
    body: bytes,
    media_type: str,
    digest: str,
    copied: set[str],
    counts: dict[str, int],
    progress: Progress | None,
) -> None:
    """Make every layer and child manifest of one manifest present, then write it under its digest."""
    if digest in copied:
        return
    copied.add(digest)
    document = _parse(body)
    children = document.get("manifests")
    if isinstance(children, list):
        for child in children:
            child_digest = _digest_of(child)
            child_body, child_media, _ = source.manifest(source_path, child_digest)
            _copy_manifest(
                source, source_path, destination, destination_path, child_body, child_media,
                child_digest, copied, counts, progress,
            )
    else:
        for descriptor in [document.get("config"), *(document.get("layers") or [])]:
            _copy_layer(source, source_path, destination, destination_path, descriptor, counts)
    destination.put_manifest(destination_path, digest, body, media_type)


def _copy_layer(
    source: Registry,
    source_path: str,
    destination: Registry,
    destination_path: str,
    descriptor: Any,
    counts: dict[str, int],
) -> None:
    digest = _digest_of(descriptor)
    if destination.has_blob(destination_path, digest):
        counts["present"] += 1
        return
    size = int(descriptor.get("size") or 0)
    with source.stream_blob(source_path, digest) as response:
        destination.write_blob(destination_path, digest, response.iter_bytes(), size)
    counts["copied"] += 1


def _digest_of(descriptor: Any) -> str:
    digest = descriptor.get("digest") if isinstance(descriptor, dict) else None
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise CopyError("A manifest names a layer without a sha256 digest.")
    return digest


def _parse(body: bytes) -> dict[str, Any]:
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CopyError("A registry returned a manifest that is not JSON.") from None
    if not isinstance(document, dict):
        raise CopyError("A registry returned a manifest that is not an object.")
    return document


__all__ = [
    "DOCKER_HUB",
    "GHCR",
    "CopyError",
    "Endpoint",
    "Progress",
    "Registry",
    "copy_image",
    "granted_actions",
    "open_registry",
]
