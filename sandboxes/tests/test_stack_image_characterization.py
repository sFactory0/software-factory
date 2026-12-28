"""Characterization of the Factory's stack images after the Core Deployment Stack removal (ADR 0148, ADR 0247)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.deployments._artifacts import COMPONENTS, artifact_plan, core_factory_plan, image_fingerprint
from sandbox.deployments._ghcr import build_stack_images
from sandbox.release_channel import (
    CORE_FACTORY_IMAGES,
    IMAGE_ENV_VARS,
    REQUIRED_RELEASE_IMAGES,
)
from sandbox.release_channel._publish import build_manifest

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "c" * 40
OWNER = "Acme"


def _ref(package: str, tag: str = f"sha-{COMMIT}") -> str:
    return f"ghcr.io/acme/software-factory-{package}:{tag}"


def test_release_env_vars_keep_their_names_and_manifest_order():
    assert list(IMAGE_ENV_VARS.items()) == [
        ("factory-backend", "FACTORY_BACKEND_IMAGE"),
        ("t3-host", "T3_HOST_IMAGE"),
        ("resources-web", "RESOURCES_WEB_IMAGE"),
    ]


def test_required_release_images_are_three_ghcr_images_and_two_environments():
    assert REQUIRED_RELEASE_IMAGES == (
        "factory-backend", "t3-host", "resources-web",
        "environment-default", "environment-modal",
    )


def test_core_factory_stack_keeps_its_release_image_membership():
    assert CORE_FACTORY_IMAGES == ("factory-backend", "environment-default", "environment-modal")


# name: (package, kind, env var, build context, Dockerfile, target)
COMPONENT_FACTS = {
    "factory-backend": ("software-factory-factory-backend", "image", "FACTORY_BACKEND_IMAGE",
                        ".", "sandboxes/Dockerfile", "api"),
    "t3-host": ("software-factory-t3-host", "image", "T3_HOST_IMAGE",
                ".", "sandboxes/Dockerfile", "t3-host"),
    "dashboard-web": ("software-factory-dashboard-web", "image", "DASHBOARD_WEB_IMAGE",
                      "dashboard", "dashboard/Dockerfile", "runner"),
    "resources-web": ("software-factory-resources-web", "image", "RESOURCES_WEB_IMAGE",
                      "resource-plane", "resource-plane/Dockerfile", "runner"),
    "environment-default": ("software-factory-environment", "environment", None, ".", None, None),
    "environment-modal": ("software-factory-environment", "environment", None, ".", None, None),
}
BACKEND_INPUTS = ("pyproject.toml", "requirements-host.lock", "readme.md", "sandboxes")


def test_component_packages_kinds_env_vars_and_build_targets_are_pinned():
    facts = {c.name: (c.package, c.kind, c.env_var, c.context, c.dockerfile, c.target) for c in COMPONENTS}
    assert facts == COMPONENT_FACTS


def test_component_fingerprint_inputs_are_pinned():
    assert {c.name: c.inputs for c in COMPONENTS} == {
        "factory-backend": BACKEND_INPUTS,
        "t3-host": BACKEND_INPUTS,
        "dashboard-web": ("dashboard",),
        "resources-web": ("resource-plane",),
        "environment-default": (),
        "environment-modal": (),
    }


def test_artifact_plan_has_no_deployment_stack_groups_or_markers():
    plan = artifact_plan(ROOT)
    assert set(plan["groups"]) == {"factory-backend", "vercel-dashboard"}
    assert set(plan["markers"]) == {"FACTORY_BACKEND_FINGERPRINT", "FACTORY_DASHBOARD_VERCEL_FINGERPRINT"}
    scoped = core_factory_plan(plan)
    assert set(scoped["components"]) == {"factory-backend", "environment-default", "environment-modal"}
    assert set(scoped["groups"]) == {"factory-backend", "vercel-dashboard"}


def test_resource_plane_fingerprint_and_plan_ignore_gitignored_data_trees(tmp_path, monkeypatch):
    resource_plane = tmp_path / "resource-plane"
    web = resource_plane / "apps" / "web"
    web.mkdir(parents=True)
    package = web / "package.json"
    package.write_text('{"name": "web"}\n', encoding="utf-8")
    baseline = image_fingerprint(tmp_path, "resources-web")
    baseline_component = artifact_plan(tmp_path)["components"]["resources-web"]

    for tree in (resource_plane / ".data", web / ".data"):
        run = tree / "test-runs" / "rp-test-0001"
        run.mkdir(parents=True)
        (run / "server.csr").write_text("temporary certificate\n", encoding="utf-8")
        (tree / "postgres" / "base").mkdir(parents=True)
        (tree / "postgres" / "base" / "data.bin").write_bytes(b"database pages")

    assert image_fingerprint(tmp_path, "resources-web") == baseline
    assert artifact_plan(tmp_path)["components"]["resources-web"] == baseline_component

    original_stat = Path.stat
    data_stats = 0

    def disappearing_data_stat(path, *args, **kwargs):
        nonlocal data_stats
        if ".data" in path.parts and path.suffix == ".csr":
            data_stats += 1
            if data_stats == 2:
                path.unlink()
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", disappearing_data_stat)
    assert image_fingerprint(tmp_path, "resources-web") == baseline
    assert artifact_plan(tmp_path)["components"]["resources-web"] == baseline_component
    assert data_stats == 0

    package.write_text('{"name": "web", "changed": true}\n', encoding="utf-8")
    assert image_fingerprint(tmp_path, "resources-web") != baseline


@pytest.mark.parametrize("stack, expected", [
    ("dashboard", {
        "FACTORY_BACKEND_IMAGE": _ref("factory-backend"),
        "T3_HOST_IMAGE": _ref("t3-host"),
    }),
    ("resource-plane", {"RESOURCES_WEB_IMAGE": _ref("resources-web")}),
])
def test_ghcr_stacks_resolve_their_declared_images(stack, expected):
    assert build_stack_images(stack, COMMIT, owner=OWNER, repo="software-factory") == expected


@pytest.mark.parametrize("stack", ["deployment-backend", "factory", "core-factory", "core-deployment"])
def test_removed_ghcr_stacks_are_refused(stack):
    with pytest.raises(ValueError, match="Unsupported GHCR image stack"):
        build_stack_images(stack, COMMIT, owner=OWNER, repo="software-factory")


class _AnonymousRegistry:
    """Answers the publisher's anonymous token and digest requests for every repository."""

    def get(self, url, **kwargs):
        return SimpleNamespace(status_code=200, json=lambda: {"token": "anonymous-token"})

    def head(self, url, **kwargs):
        digest = "sha256:" + "a" * 64
        return SimpleNamespace(status_code=200, headers={"docker-content-digest": digest, "Docker-Content-Digest": digest})


def test_publisher_names_each_release_package_under_its_owner(tmp_path):
    source = tmp_path / "software-factory-v1.0.0.tar.gz"
    source.write_bytes(b"checksummed source archive")
    manifest = build_manifest(
        owner=OWNER, repo="software-factory", version="1.0.0", commit=COMMIT,
        source_url="https://example.invalid/software-factory-v1.0.0.tar.gz", source_file=source,
        root=ROOT, dockerhub_owner="youngmahesh", http_client=_AnonymousRegistry(),
    )
    repositories = {name: image["repository"] for name, image in manifest["images"].items()}
    assert repositories == {
        "factory-backend": "ghcr.io/acme/software-factory-factory-backend",
        "t3-host": "ghcr.io/acme/software-factory-t3-host",
        "resources-web": "ghcr.io/acme/software-factory-resources-web",
        "environment-default": "docker.io/youngmahesh/software-factory-environment",
        "environment-modal": "docker.io/youngmahesh/software-factory-environment",
    }
    ghcr_names = [name for name in manifest["images"] if name.startswith(("factory", "t3", "resources"))]
    assert {manifest["images"][name]["tag"] for name in ghcr_names} == {f"sha-{COMMIT}"}
