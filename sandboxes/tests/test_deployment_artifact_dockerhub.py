"""Deployment artifact resolution checks Docker Hub environment tags (ADR 0221)."""

from __future__ import annotations

import json

import httpx

from sandbox.deployments._artifact_resolution import ensure_deployment_artifacts

COMMIT = "a" * 40
SOURCE = "c" * 40
DIGEST = "sha256:" + "d" * 64
REFERENCE = "docker.io/example-owner/software-factory-environment:env-abc"


def _plan() -> dict:
    return {
        "version": 1,
        "owner": "Acme",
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
                "reference": REFERENCE,
            },
        },
        "groups": {},
        "markers": {},
    }


def test_an_environment_tag_resolves_from_docker_hub_without_a_github_token():
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.host or ""))
        path = request.url.path
        if request.url.host == "auth.docker.io" and path == "/token":
            return httpx.Response(200, json={"token": "hub-token"})
        if request.url.host != "registry-1.docker.io":
            raise AssertionError(f"unexpected registry request: {request.url}")
        if request.method == "HEAD" and path.endswith("/manifests/env-abc"):
            return httpx.Response(200, headers={"Docker-Content-Digest": DIGEST})
        if request.method == "GET" and path.endswith("/manifests/env-abc"):
            return httpx.Response(
                200,
                headers={"Docker-Content-Digest": DIGEST},
                json={
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "config": {"digest": "sha256:config"},
                },
            )
        if request.method == "GET" and path.endswith("/blobs/sha256:config"):
            return httpx.Response(200, json={"config": {"Labels": {
                "org.opencontainers.image.revision": SOURCE,
            }}})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        resolved = ensure_deployment_artifacts(_plan(), gh_token=None, env={}, http_client=client)

    artifact = resolved["artifacts"][0]
    assert artifact["component"] == "environment-default"
    assert artifact["digest"] == DIGEST
    assert artifact["source_commit"] == SOURCE
    assert artifact["reference"] == f"{REFERENCE}@{DIGEST}"
    assert resolved["outcomes"][0]["action"] == "reused"
    assert all(host in {"auth.docker.io", "registry-1.docker.io"} for _, host in seen)
    assert json.dumps(resolved["image_vars"]) == "{}"
