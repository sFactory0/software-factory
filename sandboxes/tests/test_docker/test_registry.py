"""The Docker Cloud image mirror resolves the same fingerprint tag from Docker Hub."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sandbox.docker import _registry
from sandbox.openshell._registry import RegistryError


class Response:
    def __init__(self, status_code: int, *, token: str = "", digest: str = "", error: bool = False):
        self.status_code = status_code
        self._token = token
        self.headers = {"Docker-Content-Digest": digest}
        self._error = error

    def json(self):
        if self._error:
            raise ValueError("not json")
        return {"token": self._token}


class Client:
    def __init__(self, token: Response, manifest: Response):
        self.token = token
        self.manifest = manifest
        self.seen: list[tuple[str, str]] = []

    def get(self, url, **kwargs):
        self.seen.append(("GET", url))
        return self.token

    def head(self, url, **kwargs):
        self.seen.append(("HEAD", url))
        return self.manifest

    def close(self):
        return None


def test_a_public_docker_hub_tag_returns_its_digest():
    client = Client(
        Response(200, token="hub-token"),
        Response(200, digest="sha256:abc123"),
    )

    digest = _registry.published_digest(
        "docker.io/youngmahesh/software-factory-environment",
        "env-abc",
        http_client=client,
    )

    assert digest == "sha256:abc123"
    assert client.seen[1][1].endswith("/youngmahesh/software-factory-environment/manifests/env-abc")


def test_a_missing_docker_hub_tag_is_none():
    client = Client(Response(200, token="hub-token"), Response(404))
    assert _registry.published_digest(
        "docker.io/youngmahesh/software-factory-environment", "env-missing", http_client=client
    ) is None


def test_a_docker_hub_registry_error_is_not_reported_as_missing():
    client = Client(Response(200, token="hub-token"), Response(500))
    with pytest.raises(RegistryError, match="HTTP 500"):
        _registry.published_digest(
            "docker.io/youngmahesh/software-factory-environment", "env-fault", http_client=client
        )


def test_a_non_docker_hub_repository_uses_the_shared_ghcr_lookup(monkeypatch):
    called = []
    monkeypatch.setattr(_registry, "ghcr_digest", lambda repo, tag, **kw: called.append((repo, tag)) or "sha256:ghcr")
    assert _registry.published_digest("ghcr.io/sfactory0/software-factory-environment", "env-x") == "sha256:ghcr"
    assert called == [("ghcr.io/sfactory0/software-factory-environment", "env-x")]
