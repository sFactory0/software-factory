"""Deploy Preview Factory images are planned from the pinned checkout's input-addressed references (ADR 0215, #776).

Selective images.yml builds push only `input-<fingerprint>` tags, so a staging plan must reference those tags and
never a `sha-<commit>` tag that no selective build creates. Every test uses a fake registry and Actions API through
httpx.MockTransport; nothing reaches GHCR, GitHub, Vercel, or a Factory Host.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from sandbox.deployments import _artifact_resolution, _artifacts
from sandbox.deployments._artifact_resolution import checkout_stack_plan, prepare_deployment_artifacts
from sandbox.deployments._progress import ProviderWaitFailed, WaitingForProvider

COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
SOURCE = "c" * 40
OWNER = "Acme"
ENV = {"GH_ORG_NAME": OWNER}

# The dashboard stack as images.yml's `dashboard` job builds it: each component's env var and its package.
DASHBOARD_STACK = {
    "factory-backend": ("FACTORY_BACKEND_IMAGE", "software-factory-factory-backend"),
    "dashboard-web": ("DASHBOARD_WEB_IMAGE", "software-factory-dashboard-web"),
    "t3-host": ("T3_HOST_IMAGE", "software-factory-t3-host"),
}


def _mini_checkout(root: Path) -> Path:
    for name in (
        "pyproject.toml", "readme.md", "sandboxes/Dockerfile", "sandboxes/sandbox/web.py",
        "dashboard/Dockerfile", "dashboard/package.json", "dashboard/apps/web/page.tsx",
        "dashboard-deployer/Dockerfile", "dashboard-deployer/package.json",
        "deployment-backend/Dockerfile", "deployment-backend/compose.yml", "deployment-backend/upgrade.sh",
        "resource-plane/Dockerfile",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")
    return root


def _pinned_checkout(monkeypatch, *, head: str = COMMIT, omit: tuple[str, ...] = ()) -> None:
    """The pinned checkout renders its own plan. The subprocess is replaced by the same renderer run in-process."""

    def render(root, *, owner, repo, dockerhub_owner=None):
        plan = _artifacts.artifact_plan(Path(root), owner=owner, repo=repo, dockerhub_owner=dockerhub_owner)
        plan["components"] = {name: item for name, item in plan["components"].items() if name not in omit}
        plan["commit"] = head
        return plan

    monkeypatch.setattr(_artifact_resolution, "plan_from_checkout", render)


def _input_reference(root: Path, component: str) -> str:
    package = DASHBOARD_STACK[component][1]
    return f"ghcr.io/{OWNER.lower()}/{package}:input-{_artifacts.image_fingerprint(root, component)}"


def _digest(reference: str) -> str:
    return "sha256:" + hashlib.sha256(reference.encode()).hexdigest()


class FakeRegistry:
    """GHCR manifests for the published references, one images.yml run, and a record of every tag requested."""

    def __init__(self, published: set[str]):
        self.published = set(published)
        self.run = {"id": 7, "status": "in_progress", "conclusion": None}
        self.dispatches: list[dict] = []
        self.tags_requested: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"token": "tok"})
        if path.startswith("/v2/") and "/manifests/" in path:
            repository, tag = path[len("/v2/"):].split("/manifests/")
            reference = f"ghcr.io/{repository}:{tag}"
            self.tags_requested.append(tag)
            if reference not in self.published:
                return httpx.Response(404)
            headers = {"docker-content-digest": _digest(reference)}
            if request.method == "HEAD":
                return httpx.Response(200, headers=headers)
            return httpx.Response(200, headers=headers, json={
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "config": {"digest": f"sha256:cfg-{tag}"},
            })
        if path.startswith("/v2/") and "/blobs/" in path:
            return httpx.Response(200, json={"config": {"Labels": {"org.opencontainers.image.revision": SOURCE}}})
        if request.method == "POST" and path.endswith("/dispatches"):
            self.dispatches.append(json.loads(request.read()))
            return httpx.Response(204)
        if path.endswith("/runs"):
            run = {**self.run, "created_at": "2099-01-01T00:00:00Z", "html_url": "https://example/actions/7"}
            return httpx.Response(200, json={"workflow_runs": [run]})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")


def _client(registry: FakeRegistry) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(registry.handle))


def test_the_staging_plan_names_each_component_by_its_input_fingerprint(tmp_path, monkeypatch):
    root = _mini_checkout(tmp_path / "release")
    _pinned_checkout(monkeypatch)

    plan = checkout_stack_plan("dashboard", COMMIT, root, env=ENV)

    assert plan["commit"] == COMMIT
    assert set(plan["components"]) == set(DASHBOARD_STACK)
    for component, (env_var, package) in DASHBOARD_STACK.items():
        item = plan["components"][component]
        fingerprint = _artifacts.image_fingerprint(root, component)
        assert item["env_var"] == env_var
        assert item["package"] == package
        assert item["fingerprint"] == fingerprint
        assert item["tag"] == f"input-{fingerprint}"
        assert item["reference"] == _input_reference(root, component)
        assert "sha-" not in item["reference"]


def test_unchanged_inputs_resolve_to_their_input_tags_without_a_sha_manifest(tmp_path, monkeypatch):
    root = _mini_checkout(tmp_path / "release")
    _pinned_checkout(monkeypatch)
    plan = checkout_stack_plan("dashboard", COMMIT, root, env=ENV)
    # An earlier selective build published the input tags. This commit has no sha-tagged image at all.
    registry = FakeRegistry({_input_reference(root, component) for component in DASHBOARD_STACK})

    with _client(registry) as client:
        resolved = prepare_deployment_artifacts(
            plan, kind="staging", stack="dashboard", gh_token="ghp_tok", env=ENV, http_client=client,
        )

    assert registry.dispatches == []
    assert not any(tag.startswith("sha-") for tag in registry.tags_requested)
    expected = {
        env_var: f"{_input_reference(root, component)}@{_digest(_input_reference(root, component))}"
        for component, (env_var, _package) in DASHBOARD_STACK.items()
    }
    assert resolved["image_vars"] == expected
    assert {item["action"] for item in resolved["outcomes"]} == {"reused"}


def test_a_missing_input_tag_is_reported_and_never_replaced_by_a_sha_tag(tmp_path, monkeypatch):
    root = _mini_checkout(tmp_path / "release")
    _pinned_checkout(monkeypatch)
    plan = checkout_stack_plan("dashboard", COMMIT, root, env=ENV)
    t3_host = _input_reference(root, "t3-host")
    # A non-selective build left a sha-tagged t3-host for this commit. A fallback to it would hide the missing input tag.
    registry = FakeRegistry({
        _input_reference(root, "factory-backend"),
        _input_reference(root, "dashboard-web"),
        f"ghcr.io/{OWNER.lower()}/software-factory-t3-host:sha-{COMMIT}",
    })

    with _client(registry) as client:
        with pytest.raises(WaitingForProvider) as waiting:
            prepare_deployment_artifacts(
                plan, kind="staging", stack="dashboard", gh_token="ghp_tok", env=ENV, http_client=client,
            )
        checkpoint = waiting.value.checkpoint
        assert checkpoint.artifact_components == ["t3-host"]
        assert checkpoint.artifact_references == [t3_host]
        assert registry.dispatches == [
            {"ref": "main", "inputs": {"commit": COMMIT, "stack": "dashboard", "selective": "true"}},
        ]

        # The build completes without the input tag, so the explicit Refresh fails and names that reference.
        registry.run = {"id": 7, "status": "completed", "conclusion": "success"}
        with pytest.raises(ProviderWaitFailed) as failed:
            prepare_deployment_artifacts(
                plan, kind="staging", stack="dashboard", gh_token="ghp_tok", env=ENV, http_client=client,
                checkpoint=checkpoint.touched(refresh_requested_at="2026-12-23T00:01:00Z"),
            )

    assert t3_host in failed.value.message
    assert "sha-" not in failed.value.message
    assert not any(tag.startswith("sha-") for tag in registry.tags_requested)


def test_a_checkout_at_another_commit_cannot_plan_this_commits_images(tmp_path, monkeypatch):
    root = _mini_checkout(tmp_path / "release")
    _pinned_checkout(monkeypatch, head=OTHER_COMMIT)

    with pytest.raises(RuntimeError, match=f"not {COMMIT}"):
        checkout_stack_plan("dashboard", COMMIT, root, env=ENV)


def test_a_declared_component_missing_from_the_checkout_plan_fails_closed(tmp_path, monkeypatch):
    root = _mini_checkout(tmp_path / "release")
    _pinned_checkout(monkeypatch, omit=("t3-host",))

    with pytest.raises(RuntimeError, match="t3-host"):
        checkout_stack_plan("dashboard", COMMIT, root, env=ENV)
