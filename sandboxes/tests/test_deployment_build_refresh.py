"""Explicit Refresh build status queries the workflow once and resolves only built artifacts."""

from __future__ import annotations

import json

import httpx
import pytest

from sandbox.deployments._artifact_resolution import prepare_deployment_artifacts
from sandbox.deployments._artifact_resolution import ensure_deployment_artifacts

COMMIT = "a" * 40
SOURCE = "c" * 40


def _artifact_plan() -> dict:
    return {
        "version": 1,
        "owner": "Acme",
        "repo": "software-factory",
        "commit": COMMIT,
        "components": {
            "factory-backend": {
                "name": "factory-backend", "kind": "image", "env_var": "FACTORY_BACKEND_IMAGE",
                "package": "software-factory-factory-backend", "fingerprint": "f" * 64,
                "tag": "input-" + "f" * 64,
                "reference": "ghcr.io/acme/software-factory-factory-backend:input-" + "f" * 64,
            },
            "deployment-backend-api": {
                "name": "deployment-backend-api", "kind": "image",
                "env_var": "DEPLOYMENT_BACKEND_API_IMAGE", "package": "software-factory-deployment-backend-api",
                "fingerprint": "e" * 64, "tag": "input-" + "e" * 64,
                "reference": "ghcr.io/acme/software-factory-deployment-backend-api:input-" + "e" * 64,
            },
        },
        "groups": {"factory-backend": "g" * 64},
        "markers": {"FACTORY_BACKEND_FINGERPRINT": "g" * 64},
    }


def _registry_handler(plan: dict, *, published: set[str], built: set[str], dispatches: list[dict]):
    polls = {"n": 0}

    def package_of(path: str) -> str:
        parts = path.split("/")
        for marker in ("manifests", "blobs"):
            if marker in parts:
                parts = parts[:parts.index(marker)]
                break
        return parts[-1].rsplit(":", 1)[0]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD" and path.startswith("/v2/"):
            package = package_of(path)
            tag = path.rsplit("/", 1)[-1]
            if tag in published:
                return httpx.Response(200, headers={"docker-content-digest": f"sha256:{package}"})
            return httpx.Response(404)
        if request.method == "GET" and path.startswith("/v2/") and "/manifests/" in path:
            package = package_of(path)
            if path.rsplit("/", 1)[-1] not in published:
                return httpx.Response(404)
            return httpx.Response(
                200, headers={"docker-content-digest": f"sha256:{package}"},
                json={"mediaType": "application/vnd.oci.image.manifest.v1+json",
                      "config": {"digest": f"sha256:cfg-{package}"}},
            )
        if request.method == "GET" and "/blobs/" in path:
            return httpx.Response(200, json={"config": {"Labels": {
                "org.opencontainers.image.revision": SOURCE,
            }}})
        if request.method == "POST" and path.endswith("/dispatches"):
            dispatches.append(json.loads(request.read()))
            return httpx.Response(204)
        if request.method == "GET" and path.endswith("/runs"):
            polls["n"] += 1
            if polls["n"] == 1:
                return httpx.Response(200, json={"workflow_runs": [{
                    "id": 7, "status": "in_progress", "conclusion": None,
                    "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
                }]})
            for item in plan["components"].values():
                published.add(item["tag"])
            for item in plan["components"].values():
                built.add(item["name"])
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 7, "status": "completed", "conclusion": "success",
                "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
            }]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    return handler


def test_explicit_refresh_checks_the_workflow_once_and_resolves_built_artifacts():
    plan = _artifact_plan()
    tags = {item["tag"] for item in plan["components"].values()}
    dispatches: list[dict] = []
    built: set[str] = set()
    handler = _registry_handler(plan, published=set(), built=set(), dispatches=dispatches)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(Exception) as raised:
            ensure_deployment_artifacts(
                plan, kind="dashboard", stack="factory", gh_token="ghp_tok",
                env={"GH_ORG_NAME": "Acme"}, http_client=client,
            )
        checkpoint = raised.value.checkpoint.touched(
            refresh_requested_at="2026-12-20T00:01:00Z",
        )
        # First explicit Refresh finds the run in progress and keeps waiting without artifact calls.
        with pytest.raises(Exception) as still:
            prepare_deployment_artifacts(
                plan, kind="dashboard", stack="factory", gh_token="ghp_tok",
                env={"GH_ORG_NAME": "Acme"}, http_client=client, checkpoint=checkpoint,
            )
        updated = still.value.checkpoint
        assert updated.workflow_run_id == 7
        assert updated.provider_state == "in_progress"
        assert updated.refresh_requested_at is None
        # Second explicit Refresh sees success and resolves built components once images exist.
        published = set(tags)
        base = _registry_handler(plan, published=published, built=built, dispatches=dispatches)

        def completed(request: httpx.Request) -> httpx.Response:
            if request.method == "GET" and request.url.path.endswith("/runs/7"):
                return httpx.Response(200, json={
                    "id": 7, "status": "completed", "conclusion": "success",
                    "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
                })
            if request.method == "GET" and request.url.path.endswith("/runs"):
                return httpx.Response(200, json={"workflow_runs": [{
                    "id": 7, "status": "completed", "conclusion": "success",
                    "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/7",
                }]})
            return base(request)

        with httpx.Client(transport=httpx.MockTransport(completed)) as second:
            resolved = prepare_deployment_artifacts(
                plan, kind="dashboard", stack="factory", gh_token="ghp_tok",
                env={"GH_ORG_NAME": "Acme"}, http_client=second,
                checkpoint=updated.touched(refresh_requested_at="2026-12-20T00:02:00Z"),
            )
    assert {item["action"] for item in resolved["outcomes"]} == {"built"}
    assert tags <= {item["reference"].split("@", 1)[0].rsplit(":", 1)[1] for item in resolved["artifacts"]}
    assert len(dispatches) == 1
