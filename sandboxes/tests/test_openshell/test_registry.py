from __future__ import annotations

import httpx
import pytest

from sandbox.openshell._registry import RegistryError, published_digest

pytestmark = pytest.mark.slow_sandbox

REPOSITORY = "docker.io/example-owner/software-factory-environment"
PATH = "example-owner/software-factory-environment"
TAG = "env-" + "a" * 64
DIGEST = "sha256:" + "b" * 64


def _registry(*, token_status=200, head_status=200, digest_header=DIGEST):
    """A scripted Docker Hub: an anonymous token endpoint and one manifest tag."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "auth.docker.io" and request.url.path == "/token":
            body = {"token": "anonymous-token"} if token_status == 200 else {"errors": []}
            return httpx.Response(token_status, json=body)
        if (
            request.url.host == "registry-1.docker.io"
            and request.method == "HEAD"
            and request.url.path == f"/v2/{PATH}/manifests/{TAG}"
        ):
            headers = {"Docker-Content-Digest": digest_header} if digest_header else {}
            return httpx.Response(head_status, headers=headers)
        return httpx.Response(500)

    return handler, seen


def _check(handler, repository: str = REPOSITORY, tag: str = TAG):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return published_digest(repository, tag, http_client=client)


def test_the_digest_the_registry_names_is_returned_for_an_anonymous_pull():
    handler, seen = _registry()

    assert _check(handler) == DIGEST

    token_request = seen[0]
    assert token_request.url.params["scope"] == f"repository:{PATH}:pull"
    assert token_request.url.params["service"] == "registry.docker.io"
    assert "authorization" not in {key.lower() for key in token_request.headers}
    manifest_request = seen[1]
    assert manifest_request.method == "HEAD"
    assert manifest_request.headers["authorization"] == "Bearer anonymous-token"


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_missing_or_private_tag_is_not_published_rather_than_a_fault(status):
    handler, _ = _registry(head_status=status, digest_header=None)

    assert _check(handler) is None


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_refused_anonymous_token_means_the_package_is_not_public(status):
    handler, seen = _registry(token_status=status)

    assert _check(handler) is None
    assert len(seen) == 1


@pytest.mark.parametrize("status", [500, 503])
def test_a_registry_server_fault_raises_and_is_never_reported_as_missing(status):
    handler, _ = _registry(head_status=status, digest_header=None)

    with pytest.raises(RegistryError, match=f"HTTP {status}"):
        _check(handler)


def test_a_refused_anonymous_token_raises():
    handler, _ = _registry(token_status=500)

    with pytest.raises(RegistryError, match="anonymous read token"):
        _check(handler)


def test_a_success_without_a_digest_header_raises():
    handler, _ = _registry(digest_header=None)

    with pytest.raises(RegistryError, match="did not report a digest"):
        _check(handler)


def test_an_unreachable_registry_raises_with_the_exception_kind_only():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused by example.invalid")

    with pytest.raises(RegistryError, match="could not be reached \\(ConnectError\\)") as caught:
        _check(handler)
    assert "example.invalid" not in str(caught.value)


@pytest.mark.parametrize(
    "repository",
    ["ghcr.io/example-owner/software-factory-environment", "docker.io/software-factory-environment"],
)
def test_only_two_part_docker_hub_repositories_are_checked(repository):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(500))) as client:
        with pytest.raises(RegistryError, match="not a Docker Hub repository reference"):
            published_digest(repository, TAG, http_client=client)
