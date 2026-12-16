"""Tests for on-demand GHCR container image resolution, manifest verification, and workflow dispatch."""

from __future__ import annotations

from pathlib import Path
import json
import re

import httpx
import pytest
import yaml

from sandbox.deployments._ghcr import (
    build_stack_images,
    check_ghcr_manifest_exists,
    ensure_dashboard_deploy_images,
    ensure_stack_images,
    resolve_or_build_stack_images,
)


COMMIT = "a" * 40


def test_build_stack_images_lowercases_owner_and_pins_commit_tag():
    imgs = build_stack_images("dashboard", COMMIT, owner="YoungMahesh")
    assert imgs == {
        "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{COMMIT}",
        "DASHBOARD_WEB_IMAGE": f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{COMMIT}",
        "FACTORY_AUTOMATION_WORKER_IMAGE": f"ghcr.io/youngmahesh/software-factory-automation-worker:sha-{COMMIT}",
        "FACTORY_AUTOMATION_BASE_IMAGE": f"ghcr.io/youngmahesh/software-factory-automation-runtime:sha-{COMMIT}",
        "T3_HOST_IMAGE": f"ghcr.io/youngmahesh/software-factory-t3-host:sha-{COMMIT}",
        "FACTORY_TESTING_WORKER_IMAGE": f"ghcr.io/youngmahesh/software-factory-testing-runner:sha-{COMMIT}",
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
    required_image_vars.add("FACTORY_AUTOMATION_BASE_IMAGE")
    required_image_vars.add("T3_HOST_IMAGE")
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


ENVIRONMENT_RUNS_PATH = "/repos/sFactory0/software-factory/actions/workflows/openshell-image.yml/runs"
ENVIRONMENT_DISPATCH_PATH = "/repos/sFactory0/software-factory/actions/workflows/openshell-image.yml/dispatches"


def _workflow_dispatch_inputs(path: Path) -> set[str]:
    workflow = yaml.safe_load(path.read_text())
    triggers = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` key as True
    return set(triggers["workflow_dispatch"]["inputs"])


def test_dashboard_deploy_images_start_environment_build_first_and_wait_for_it_when_stack_images_exist():
    root = Path(__file__).resolve().parents[2]
    declared_inputs = _workflow_dispatch_inputs(root / ".github/workflows/openshell-image.yml")
    events: list[tuple] = []
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.url.host == "ghcr.io":
            events.append(("manifest-check", path))
            return httpx.Response(200)  # every stack image is already published
        if request.method == "POST" and path == ENVIRONMENT_DISPATCH_PATH:
            events.append(("dispatch", path, json.loads(request.read())))
            return httpx.Response(204)
        if request.method == "GET" and path == ENVIRONMENT_RUNS_PATH:
            polls["n"] += 1
            events.append(("poll", path))
            completed = polls["n"] > 1
            run = {
                "id": 7,
                "status": "completed" if completed else "in_progress",
                "conclusion": "success" if completed else None,
                "created_at": "2099-01-01T00:00:00Z",
                "html_url": "https://github.com/sFactory0/software-factory/actions/runs/7",
            }
            return httpx.Response(200, json={"workflow_runs": [run]})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    logs: list[str] = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        imgs = ensure_dashboard_deploy_images(
            COMMIT,
            gh_token="ghp_tok",
            env={"GH_ORG_NAME": "sFactory0"},
            log=logs.append,
            http_client=client,
            sleep_fn=lambda _s: None,
        )

    dispatches = [event for event in events if event[0] == "dispatch"]
    assert dispatches == [("dispatch", ENVIRONMENT_DISPATCH_PATH, {"ref": "main", "inputs": {"commit": COMMIT}})]
    assert set(dispatches[0][2]["inputs"]) == declared_inputs
    first_manifest_check = next(i for i, event in enumerate(events) if event[0] == "manifest-check")
    assert events.index(dispatches[0]) < first_manifest_check
    assert polls["n"] == 2
    assert all(event[1] == ENVIRONMENT_RUNS_PATH for event in events if event[0] == "poll")
    assert imgs["FACTORY_BACKEND_IMAGE"].endswith(f":sha-{COMMIT}")
    assert any("Development Sandbox Environment Image built" in line for line in logs)


def test_dashboard_deploy_images_raise_when_environment_build_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.url.host == "ghcr.io":
            return httpx.Response(200)
        if request.method == "POST":
            return httpx.Response(204)
        if request.method == "GET" and path == ENVIRONMENT_RUNS_PATH:
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 8,
                "status": "completed",
                "conclusion": "failure",
                "created_at": "2099-01-01T00:00:00Z",
                "html_url": "https://github.com/sFactory0/software-factory/actions/runs/8",
            }]})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match=r"openshell-image\.yml' failed \(failure\)"):
            ensure_dashboard_deploy_images(
                COMMIT,
                gh_token="ghp_tok",
                env={"GH_ORG_NAME": "sFactory0"},
                sleep_fn=lambda _s: None,
                http_client=client,
            )


def test_dashboard_deploy_images_require_a_token_before_any_request():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match="GH_TOKEN is required"):
            ensure_dashboard_deploy_images(COMMIT, gh_token="  ", http_client=client)
