"""Tests for on-demand GHCR container image resolution, manifest verification, and workflow dispatch."""

from __future__ import annotations

from pathlib import Path
import re

import httpx
import pytest
import yaml

from sandbox.deployments._ghcr import (
    build_stack_images,
    check_ghcr_manifest_exists,
    ensure_stack_images,
    resolve_or_build_stack_images,
)


COMMIT = "a" * 40


def test_build_stack_images_lowercases_owner_and_pins_commit_tag():
    imgs = build_stack_images("dashboard", COMMIT, owner="YoungMahesh")
    assert imgs == {
        "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{COMMIT}",
        "DASHBOARD_WEB_IMAGE": f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{COMMIT}",
    }
    assert build_stack_images("deployer", COMMIT, owner="sFactory0") == {
        "DEPLOYER_WEB_IMAGE": f"ghcr.io/sfactory0/software-factory-deployer-web:sha-{COMMIT}",
    }
    assert build_stack_images("resource-plane", COMMIT, owner="sFactory0") == {
        "RESOURCES_WEB_IMAGE": f"ghcr.io/sfactory0/software-factory-resources-web:sha-{COMMIT}",
    }


def test_check_ghcr_manifest_exists_uses_bearer_token_and_handles_200_vs_404():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), dict(request.headers)))
        if request.url.host == "ghcr.io" and request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok-123"})
        if request.url.path.endswith(f"/manifests/sha-{COMMIT}"):
            return httpx.Response(200)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert check_ghcr_manifest_exists(
            f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{COMMIT}",
            gh_token="ghp_secret",
            http_client=client,
        )
        assert not check_ghcr_manifest_exists(
            "ghcr.io/youngmahesh/software-factory-dashboard-web:sha-" + ("b" * 40),
            gh_token="ghp_secret",
            http_client=client,
        )
    assert seen[0][0] == "GET"
    assert seen[1][2]["authorization"] == "Bearer tok-123"


def test_ensure_stack_images_fast_path_skips_workflow_dispatch_when_manifests_present():
    dispatches = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/repos/"):
            dispatches.append(request.url.path)
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        return httpx.Response(200)

    logs = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        imgs = ensure_stack_images(
            "deployer",
            COMMIT,
            gh_token="ghp_tok",
            owner="YoungMahesh",
            log=logs.append,
            http_client=client,
        )
    assert imgs["DEPLOYER_WEB_IMAGE"].endswith(f":sha-{COMMIT}")
    assert dispatches == []
    assert any("Prebuilt GHCR images verified" in line for line in logs)


def test_ensure_stack_images_dispatches_workflow_when_missing_and_waits_for_completion():
    built = {"done": False}
    poll_count = {"n": 0}
    dispatch_bodies = []
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / ".github/workflows/images.yml").read_text())
    published_packages = {
        f"software-factory-{entry['name']}"
        for entry in workflow["jobs"]["dashboard"]["strategy"]["matrix"]["include"]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD":
            package = request.url.path.split("/")[3]
            return httpx.Response(200 if built["done"] and package in published_packages else 404)
        if request.method == "POST" and request.url.path.endswith("/dispatches"):
            dispatch_bodies.append(request.read().decode("utf-8"))
            return httpx.Response(204)
        if request.method == "GET" and request.url.path.endswith("/runs"):
            poll_count["n"] += 1
            if poll_count["n"] == 1:
                return httpx.Response(200, json={
                    "workflow_runs": [{
                        "id": 99,
                        "status": "in_progress",
                        "conclusion": None,
                        "created_at": "2099-01-01T00:00:00Z",
                        "html_url": "https://github.com/YoungMahesh/software-factory/actions/runs/99",
                    }]
                })
            built["done"] = True
            return httpx.Response(200, json={
                "workflow_runs": [{
                    "id": 99,
                    "status": "completed",
                    "conclusion": "success",
                    "created_at": "2099-01-01T00:00:00Z",
                    "html_url": "https://github.com/YoungMahesh/software-factory/actions/runs/99",
                }]
            })
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        imgs = ensure_stack_images(
            "dashboard",
            COMMIT,
            gh_token="ghp_tok",
            owner="YoungMahesh",
            sleep_fn=lambda _s: None,
            http_client=client,
        )
    assert len(dispatch_bodies) == 1
    assert f'"commit": "{COMMIT}"' in dispatch_bodies[0] or f'"commit":"{COMMIT}"' in dispatch_bodies[0]
    assert imgs["FACTORY_BACKEND_IMAGE"].endswith(f":sha-{COMMIT}")
    compose = yaml.safe_load((root / "dashboard/docker-compose.prod.yml").read_text())
    required_image_vars = {
        re.match(r"\$\{(\w+)", service["image"])[1]
        for service in compose["services"].values()
    }
    assert set(imgs) == required_image_vars


def test_ensure_stack_images_fails_on_failed_workflow():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD":
            return httpx.Response(404)
        if request.method == "POST":
            return httpx.Response(204)
        if request.method == "GET":
            return httpx.Response(200, json={
                "workflow_runs": [{
                    "id": 77,
                    "status": "completed",
                    "conclusion": "failure",
                    "created_at": "2099-01-01T00:00:00Z",
                    "html_url": "https://github.com/YoungMahesh/software-factory/actions/runs/77",
                }]
            })
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match="failure"):
            ensure_stack_images(
                "deployer",
                COMMIT,
                gh_token="ghp_tok",
                owner="YoungMahesh",
                sleep_fn=lambda _s: None,
                http_client=client,
            )


def test_images_workflow_yaml_is_manual_dispatch_only():
    workflow_path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "images.yml"
    parsed = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    # PyYAML parses bare `on:` as boolean True if unquoted, handle both cleanly.
    on_section = parsed.get("on") if "on" in parsed else parsed.get(True)
    assert isinstance(on_section, dict)
    assert "workflow_dispatch" in on_section
    assert "push" not in on_section
    assert "pull_request" not in on_section


def test_resolve_or_build_stack_images_rejects_missing_sha_when_enforced():
    with pytest.raises(ValueError, match="clean 40-character Git commit SHA"):
        resolve_or_build_stack_images("dashboard", None, enforce_pinned=True)


def test_ensure_stack_images_prefers_ghcr_token_for_registry_manifest_checks():
    import base64

    seen_token_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ghcr.io" and request.url.path == "/token":
            seen_token_auth.append(request.headers.get("authorization"))
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD":
            return httpx.Response(200)
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        imgs = ensure_stack_images(
            "deployer",
            COMMIT,
            gh_token="ghp_actions_only",
            env={"GHCR_TOKEN": "ghp_packages_read"},
            owner="sFactory0",
            http_client=client,
        )
    assert imgs["DEPLOYER_WEB_IMAGE"].endswith(f":sha-{COMMIT}")
    expected_basic = "Basic " + base64.b64encode(b"x-access-token:ghp_packages_read").decode("ascii")
    assert seen_token_auth == [expected_basic]
