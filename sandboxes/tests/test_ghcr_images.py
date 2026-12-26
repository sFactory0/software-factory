"""Tests for on-demand GHCR container image resolution, manifest verification, and workflow dispatch."""

from __future__ import annotations

from pathlib import Path
import json
import re

import httpx
import pytest
import yaml

from sandbox.deployments._ghcr import (
    GhcrAuthorizationError,
    GhcrRegistryError,
    build_stack_images,
    check_ghcr_manifest_exists,
    ensure_factory_images,
    ensure_stack_images,
    resolve_or_build_stack_images,
)


COMMIT = "a" * 40


def test_build_stack_images_lowercases_owner_and_pins_commit_tag():
    imgs = build_stack_images("dashboard", COMMIT, owner="YoungMahesh")
    assert imgs == {
        "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{COMMIT}",
        "T3_HOST_IMAGE": f"ghcr.io/youngmahesh/software-factory-t3-host:sha-{COMMIT}",
    }
    assert build_stack_images("deployment-backend", COMMIT, owner="sFactory0") == {
        "DEPLOYMENT_BACKEND_API_IMAGE": f"ghcr.io/sfactory0/software-factory-deployment-backend-api:sha-{COMMIT}",
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": f"ghcr.io/sfactory0/software-factory-deployment-backend-worker:sha-{COMMIT}",
    }
    with pytest.raises(ValueError, match="Unsupported GHCR image stack: deployer"):
        build_stack_images("deployer", COMMIT, owner="sFactory0")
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


REJECTED_TOKEN = "ghp_rejected_secret"
REFUSED_IMAGE = f"ghcr.io/sfactory0/software-factory-deployment-backend-api:sha-{COMMIT}"


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_pull_token_raises_the_named_error_with_its_supported_path(status):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/token"
        return httpx.Response(status)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrAuthorizationError) as refused:
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)

    message = str(refused.value)
    assert f"sfactory0/software-factory-deployment-backend-api (HTTP {status})" in message
    assert "the GitHub token from GHCR_TOKEN or GH_TOKEN was rejected" in message
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in message
    assert "from the Factory Host" in message
    assert REJECTED_TOKEN not in message


def test_a_refused_anonymous_pull_says_that_no_token_is_set():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrAuthorizationError, match=re.escape(
            "(HTTP 401): no GitHub token is set (GHCR_TOKEN and GH_TOKEN are unset)"
        )):
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=None, http_client=client)


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_manifest_check_raises_the_same_named_error(status):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        return httpx.Response(status)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrAuthorizationError, match=rf"HTTP {status}\): the GitHub token"):
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)


def test_other_manifest_failures_raise_the_named_registry_error_not_a_refusal():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        return httpx.Response(500)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrRegistryError, match="failed .HTTP 500.") as failed:
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)
    assert not isinstance(failed.value, GhcrAuthorizationError)
    assert REJECTED_TOKEN not in str(failed.value)


@pytest.mark.parametrize("status", [302, 429, 500, 503])
def test_a_pull_token_error_other_than_a_refusal_raises_the_named_registry_error(status):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(status))) as client:
        with pytest.raises(GhcrRegistryError, match=re.escape(
            f"sfactory0/software-factory-deployment-backend-api (HTTP {status})"
        )) as failed:
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)
    assert not isinstance(failed.value, GhcrAuthorizationError)
    assert REJECTED_TOKEN not in str(failed.value)


def test_a_pull_token_connect_error_raises_the_named_registry_error_with_the_exception_class():
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with httpx.Client(transport=httpx.MockTransport(unreachable)) as client:
        with pytest.raises(GhcrRegistryError, match=re.escape(
            "sfactory0/software-factory-deployment-backend-api (ConnectError)"
        )) as failed:
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)
    assert REJECTED_TOKEN not in str(failed.value)


@pytest.mark.parametrize("body", [b"{}", b"<html>not a token</html>"], ids=["json", "non-json"])
def test_a_200_token_response_without_a_token_names_the_status(body):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body))) as client:
        with pytest.raises(GhcrRegistryError, match=re.escape(
            "did not return a bearer token for sfactory0/software-factory-deployment-backend-api (HTTP 200)"
        )):
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)


def test_a_manifest_transport_error_raises_the_named_registry_error_with_the_exception_class():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        raise httpx.ReadTimeout("timed out")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrRegistryError, match=re.escape("could not be completed (ReadTimeout)")) as failed:
            check_ghcr_manifest_exists(REFUSED_IMAGE, gh_token=REJECTED_TOKEN, http_client=client)
    assert REJECTED_TOKEN not in str(failed.value)


def test_a_stack_image_still_missing_after_its_workflow_raises_the_registry_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD":
            return httpx.Response(404)
        if request.method == "POST":
            return httpx.Response(204)
        return httpx.Response(200, json={"workflow_runs": [{
            "id": 5, "status": "completed", "conclusion": "success",
            "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/5",
        }]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(GhcrRegistryError, match=r"remain missing \(HTTP 404\): .*software-factory-resources-web"):
            ensure_stack_images(
                "resource-plane", COMMIT, gh_token="ghp_tok", owner="sFactory0",
                sleep_fn=lambda _s: None, http_client=client,
            )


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
            "resource-plane",
            COMMIT,
            gh_token="ghp_tok",
            owner="YoungMahesh",
            log=logs.append,
            http_client=client,
        )
    assert imgs["RESOURCES_WEB_IMAGE"].endswith(f":sha-{COMMIT}")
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
    compose = yaml.safe_load((root / "dashboard/docker-compose.stack.yml").read_text())
    required_image_vars = {
        re.match(r"\$\{(\w+)", service["image"])[1]
        for service in compose["services"].values()
    }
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
                "resource-plane",
                COMMIT,
                gh_token="ghp_tok",
                owner="YoungMahesh",
                sleep_fn=lambda _s: None,
                http_client=client,
            )


def test_cli_image_wait_remains_bounded_by_its_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.method == "HEAD":
            return httpx.Response(404)
        if request.method == "POST" and request.url.path.endswith("/dispatches"):
            return httpx.Response(204)
        if request.method == "GET" and request.url.path.endswith("/runs"):
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 9, "status": "in_progress", "conclusion": None,
                "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/9",
            }]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    now = {"t": 0.0}

    def sleep(seconds: float) -> None:
        now["t"] += seconds

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(TimeoutError, match="Timed out after 5s"):
            ensure_stack_images(
                "resource-plane", COMMIT, gh_token="ghp_tok", owner="YoungMahesh",
                http_client=client, timeout_secs=5, poll_interval=2.0,
                clock_fn=lambda: now["t"], sleep_fn=sleep,
            )
    assert now["t"] == 6.0  # bounded at three polls: 0, 2, 4 then exits past 5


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
            "resource-plane",
            COMMIT,
            gh_token="ghp_actions_only",
            env={"GHCR_TOKEN": "ghp_packages_read"},
            owner="sFactory0",
            http_client=client,
        )
    assert imgs["RESOURCES_WEB_IMAGE"].endswith(f":sha-{COMMIT}")
    expected_basic = "Basic " + base64.b64encode(b"x-access-token:ghp_packages_read").decode("ascii")
    assert seen_token_auth == [expected_basic]


FACTORY_DISPATCH_PATH = "/repos/sFactory0/software-factory/actions/workflows/images.yml/dispatches"
FACTORY_RUNS_PATH = "/repos/sFactory0/software-factory/actions/workflows/images.yml/runs"


def _checkout_tree(root: Path) -> Path:
    """A minimal repository tree with the directories the image copies (ADR 0201)."""
    files = {
        "sandboxes/shared/startup.sh": "echo start\n",
        "sandboxes/scripts/helper.sh": "true\n",
        "app-template/base/package.json": "{}\n",
        "sandboxes/sandbox/__init__.py": "\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _factory_handler(published: set[str], *, dispatches: list, runs_status=None, on_dispatch=None):
    """A GitHub, GHCR, and Docker Hub stand-in: tags in `published` exist; a dispatch can publish more."""
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "ghcr.io" and path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if request.url.host == "ghcr.io" and request.method == "HEAD":
            return httpx.Response(200 if path.rsplit("/", 1)[-1] in published else 404)
        if request.url.host == "auth.docker.io" and path == "/token":
            return httpx.Response(200, json={"token": "hub-tok"})
        if request.url.host == "registry-1.docker.io" and request.method == "HEAD":
            present = path.rsplit("/", 1)[-1] in published
            headers = {"Docker-Content-Digest": "sha256:" + "a" * 64} if present else {}
            return httpx.Response(200 if present else 404, headers=headers)
        if request.method == "POST" and path == FACTORY_DISPATCH_PATH:
            dispatches.append(json.loads(request.read()))
            if on_dispatch:
                on_dispatch(published)
            return httpx.Response(204)
        if request.method == "GET" and path == FACTORY_RUNS_PATH:
            polls["n"] += 1
            completed = polls["n"] > 1
            conclusion = (runs_status or "success") if completed else None
            return httpx.Response(200, json={"workflow_runs": [{
                "id": 9,
                "status": "completed" if completed else "in_progress",
                "conclusion": conclusion,
                "created_at": "2099-01-01T00:00:00Z",
                "html_url": "https://github.com/sFactory0/software-factory/actions/runs/9",
            }]})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    return handler


def test_factory_images_dispatch_nothing_when_every_image_and_environment_tag_is_published(tmp_path):
    from shared.image._dockerfile import environment_tags_for_checkout

    root = _checkout_tree(tmp_path / "checkout")
    tags = environment_tags_for_checkout(root)
    published = {f"sha-{COMMIT}", *tags}
    dispatches: list = []
    logs: list[str] = []
    with httpx.Client(transport=httpx.MockTransport(_factory_handler(published, dispatches=dispatches))) as client:
        imgs = ensure_factory_images(
            COMMIT, gh_token="ghp_tok", checkout_root=root, env={"GH_ORG_NAME": "sFactory0", "DOCKERHUB_OWNER": "Example-Owner"},
            log=logs.append, http_client=client, sleep_fn=lambda _s: None,
        )
    assert dispatches == []
    assert imgs == build_stack_images("factory", COMMIT, owner="sFactory0")
    assert {"DEPLOYMENT_BACKEND_API_IMAGE", "DEPLOYMENT_BACKEND_WORKER_IMAGE", "T3_HOST_IMAGE"} <= set(imgs)
    assert not {"DEPLOYER_WEB_IMAGE", "DASHBOARD_WEB_IMAGE"} & set(imgs)
    assert any("verified" in line for line in logs)


def test_factory_images_run_one_images_workflow_for_missing_environment_tags_and_wait_for_it(tmp_path):
    from shared.image._dockerfile import environment_tags_for_checkout

    root = _checkout_tree(tmp_path / "checkout")
    tags = environment_tags_for_checkout(root)
    published = {f"sha-{COMMIT}"}
    dispatches: list = []
    handler = _factory_handler(published, dispatches=dispatches, on_dispatch=lambda done: done.update(tags))
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        ensure_factory_images(
            COMMIT, gh_token="ghp_tok", checkout_root=root, env={"GH_ORG_NAME": "sFactory0", "DOCKERHUB_OWNER": "Example-Owner"},
            http_client=client, sleep_fn=lambda _s: None,
        )
    assert dispatches == [{"ref": "main", "inputs": {"commit": COMMIT, "stack": "factory"}}]
    assert set(tags) <= published


def test_factory_images_fail_before_maintenance_when_an_environment_tag_is_still_missing(tmp_path):
    root = _checkout_tree(tmp_path / "checkout")
    published = {f"sha-{COMMIT}"}
    with httpx.Client(transport=httpx.MockTransport(_factory_handler(published, dispatches=[]))) as client:
        with pytest.raises(RuntimeError, match=r"remain missing: .*env-"):
            ensure_factory_images(
                COMMIT, gh_token="ghp_tok", checkout_root=root, env={"GH_ORG_NAME": "sFactory0", "DOCKERHUB_OWNER": "Example-Owner"},
                http_client=client, sleep_fn=lambda _s: None,
            )


def test_factory_images_never_dispatch_without_a_token(tmp_path):
    root = _checkout_tree(tmp_path / "checkout")
    dispatches: list = []
    with httpx.Client(transport=httpx.MockTransport(_factory_handler({f"sha-{COMMIT}"}, dispatches=dispatches))) as client:
        with pytest.raises(RuntimeError, match="GH_TOKEN is not configured"):
            ensure_factory_images(COMMIT, gh_token=" ", checkout_root=root, http_client=client, sleep_fn=lambda _s: None)
    assert dispatches == []
