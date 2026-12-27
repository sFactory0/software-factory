"""Token-path failures in deployment artifact resolution raise named registry errors (issue #1008).

Offline: httpx.MockTransport answers only the token endpoint, and any other request fails the test.
"""

from __future__ import annotations

import httpx
import pytest

from sandbox.deployments._artifact_resolution import prepare_deployment_artifacts, resolve_registry_artifact
from sandbox.deployments._ghcr import GhcrAuthorizationError, GhcrRegistryError
from shared.image._registry import RegistryError

COMMIT = "a" * 40
GH_TOKEN = "ghp-test-secret-never-printed"
REPOSITORY = "example-owner/software-factory-environment"
REFERENCES = {
    "ghcr": f"ghcr.io/{REPOSITORY}:env-abc",
    "docker": f"docker.io/{REPOSITORY}:env-abc",
}
TOKEN_HOSTS = {"ghcr": "ghcr.io", "docker": "auth.docker.io"}
# Non-refusal failures of the token request. 401 and 403 are GHCR refusals; a Docker Hub 401 or 403 is a RegistryError.
FAILURES = ("http-429", "http-500", "transport", "tokenless", "non-json")
REFUSALS = ("http-401", "http-403")
RESOLVE_CASES = [(registry, failure) for registry in REFERENCES for failure in (*FAILURES, *REFUSALS)]
# prepare_deployment_artifacts reaches the Docker Hub token through the shared published_digest, which reads a
# 401 or 403 as "not published" (ADR 0221, unchanged), so only the non-refusal failures apply to Docker Hub there.
PREPARE_CASES = (
    [("ghcr", failure) for failure in (*FAILURES, *REFUSALS)]
    + [("docker", failure) for failure in FAILURES]
)


def _answer(failure: str, request: httpx.Request) -> httpx.Response:
    if failure == "transport":
        raise httpx.ConnectError("connection refused", request=request)
    if failure.startswith("http-"):
        return httpx.Response(int(failure.removeprefix("http-")), request=request)
    if failure == "tokenless":
        return httpx.Response(200, json={"expires_in": 300}, request=request)
    return httpx.Response(200, content=b"<html>not json</html>", request=request)


def _token_endpoint_only(registry: str, failure: str) -> httpx.MockTransport:
    host = TOKEN_HOSTS[registry]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != host or request.url.path != "/token":
            raise AssertionError(f"unexpected request outside the token endpoint: {request.method} {request.url}")
        return _answer(failure, request)

    return httpx.MockTransport(handler)


def _expected(registry: str, failure: str) -> type[RuntimeError]:
    if registry == "docker":
        return RegistryError
    return GhcrAuthorizationError if failure in REFUSALS else GhcrRegistryError


def _plan(reference: str) -> dict:
    return {
        "version": 1,
        "owner": "example-owner",
        "repo": "software-factory",
        "commit": COMMIT,
        "components": {
            "environment-default": {
                "name": "environment-default",
                "kind": "environment",
                "env_var": None,
                "package": "software-factory-environment",
                "fingerprint": "f" * 64,
                "tag": "env-abc",
                "reference": reference,
            },
        },
        "groups": {},
        "markers": {},
    }


@pytest.mark.parametrize(("registry", "failure"), RESOLVE_CASES)
def test_a_token_failure_in_artifact_resolution_raises_the_named_error(registry, failure):
    with httpx.Client(transport=_token_endpoint_only(registry, failure)) as client:
        with pytest.raises(_expected(registry, failure)) as caught:
            resolve_registry_artifact(REFERENCES[registry], gh_token=GH_TOKEN, http_client=client)
    assert REPOSITORY in str(caught.value)
    assert GH_TOKEN not in str(caught.value)


@pytest.mark.parametrize(("registry", "failure"), PREPARE_CASES)
def test_a_token_failure_reaches_the_prepare_caller_as_the_named_error(registry, failure):
    with httpx.Client(transport=_token_endpoint_only(registry, failure)) as client:
        with pytest.raises(_expected(registry, failure)) as caught:
            prepare_deployment_artifacts(
                _plan(REFERENCES[registry]), kind="deployment", stack="factory",
                gh_token=GH_TOKEN, env={}, http_client=client,
            )
    assert GH_TOKEN not in str(caught.value)
