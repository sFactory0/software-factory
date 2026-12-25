"""Characterization of the Factory's stack images before they are declared once (ADR 0148 decision 7).

The literals below are what the modules report today: environment variable names, packages, build contexts and
targets, stack membership, workflow matrices and cleanup lists. Each declaration slice must leave every value unchanged.
"""

from __future__ import annotations

from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import yaml

from sandbox.deployments._artifacts import COMPONENTS, core_deployment_plan, core_factory_plan
from sandbox.deployments._ghcr import build_stack_images
from sandbox.deployments._host_storage import factory_image_cleanup_script, keep_image_refs
from sandbox.release_channel import (
    CORE_DEPLOYMENT_IMAGES,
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


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    return workflow.get(True) or workflow.get("on") or {}


def test_release_env_vars_keep_their_names_and_manifest_order():
    assert list(IMAGE_ENV_VARS.items()) == [
        ("factory-backend", "FACTORY_BACKEND_IMAGE"),
        ("t3-host", "T3_HOST_IMAGE"),
        ("deployment-backend-api", "DEPLOYMENT_BACKEND_API_IMAGE"),
        ("deployment-backend-worker", "DEPLOYMENT_BACKEND_WORKER_IMAGE"),
        ("resources-web", "RESOURCES_WEB_IMAGE"),
    ]


def test_required_release_images_are_five_images_and_two_environments():
    assert REQUIRED_RELEASE_IMAGES == (
        "factory-backend", "t3-host", "deployment-backend-api", "deployment-backend-worker", "resources-web",
        "environment-default", "environment-modal",
    )


def test_core_stacks_keep_their_release_image_membership():
    assert CORE_FACTORY_IMAGES == ("factory-backend", "environment-default", "environment-modal")
    assert CORE_DEPLOYMENT_IMAGES == ("deployment-backend-api", "deployment-backend-worker")


# name: (package, kind, env var, build context, Dockerfile, target)
COMPONENT_FACTS = {
    "factory-backend": ("software-factory-factory-backend", "image", "FACTORY_BACKEND_IMAGE",
                        ".", "sandboxes/Dockerfile", "api"),
    "t3-host": ("software-factory-t3-host", "image", "T3_HOST_IMAGE",
                ".", "sandboxes/Dockerfile", "t3-host"),
    "dashboard-web": ("software-factory-dashboard-web", "image", "DASHBOARD_WEB_IMAGE",
                      "dashboard", "dashboard/Dockerfile", "runner"),
    "deployment-backend-api": ("software-factory-deployment-backend-api", "image", "DEPLOYMENT_BACKEND_API_IMAGE",
                               ".", "deployment-backend/Dockerfile", "api"),
    "deployment-backend-worker": ("software-factory-deployment-backend-worker", "image",
                                  "DEPLOYMENT_BACKEND_WORKER_IMAGE", ".", "deployment-backend/Dockerfile", "worker"),
    "resources-web": ("software-factory-resources-web", "image", "RESOURCES_WEB_IMAGE",
                      "resource-plane", "resource-plane/Dockerfile", "runner"),
    "environment-default": ("software-factory-environment", "environment", None, ".", None, None),
    "environment-modal": ("software-factory-environment", "environment", None, ".", None, None),
}
BACKEND_INPUTS = ("pyproject.toml", "readme.md", "sandboxes")


def test_component_packages_kinds_env_vars_and_build_targets_are_pinned():
    facts = {c.name: (c.package, c.kind, c.env_var, c.context, c.dockerfile, c.target) for c in COMPONENTS}
    assert facts == COMPONENT_FACTS


def test_component_fingerprint_inputs_are_pinned():
    assert {c.name: c.inputs for c in COMPONENTS} == {
        "factory-backend": BACKEND_INPUTS,
        "t3-host": BACKEND_INPUTS,
        "dashboard-web": ("dashboard",),
        "deployment-backend-api": BACKEND_INPUTS,
        "deployment-backend-worker": BACKEND_INPUTS,
        "resources-web": ("resource-plane",),
        "environment-default": (),
        "environment-modal": (),
    }


def _plan_with_every_component() -> dict:
    return {
        "version": 1, "owner": OWNER, "repo": "software-factory", "commit": COMMIT,
        "components": {c.name: {"name": c.name} for c in COMPONENTS},
        "groups": {"factory-backend": "1", "vercel-dashboard": "3", "deployment-backend": "4", "vercel-deployer": "6"},
        "markers": {
            "FACTORY_BACKEND_FINGERPRINT": "1", "FACTORY_DASHBOARD_VERCEL_FINGERPRINT": "3",
            "DEPLOYMENT_BACKEND_FINGERPRINT": "4", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": "6",
        },
    }


def test_core_stack_plans_keep_their_components_and_groups():
    plan = _plan_with_every_component()
    factory = core_factory_plan(plan)
    deployment = core_deployment_plan(plan)
    assert set(factory["components"]) == {"factory-backend", "environment-default", "environment-modal"}
    assert set(factory["groups"]) == {"factory-backend", "vercel-dashboard"}
    assert set(deployment["components"]) == {"deployment-backend-api", "deployment-backend-worker"}
    assert set(deployment["groups"]) == {"deployment-backend", "vercel-deployer"}


@pytest.mark.parametrize("stack, expected", [
    ("dashboard", {
        "FACTORY_BACKEND_IMAGE": _ref("factory-backend"),
        "T3_HOST_IMAGE": _ref("t3-host"),
    }),
    ("resource-plane", {"RESOURCES_WEB_IMAGE": _ref("resources-web")}),
    ("deployment-backend", {
        "DEPLOYMENT_BACKEND_API_IMAGE": _ref("deployment-backend-api"),
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": _ref("deployment-backend-worker"),
    }),
    ("factory", {
        "FACTORY_BACKEND_IMAGE": _ref("factory-backend"),
        "T3_HOST_IMAGE": _ref("t3-host"),
        "DEPLOYMENT_BACKEND_API_IMAGE": _ref("deployment-backend-api"),
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": _ref("deployment-backend-worker"),
    }),
])
def test_ghcr_stacks_resolve_their_declared_images(stack, expected):
    assert build_stack_images(stack, COMMIT, owner=OWNER, repo="software-factory") == expected


def test_core_stacks_are_not_ghcr_resolution_stacks():
    # core-factory and core-deployment resolve through the Official Release Channel instead (release_channel/_deploy.py).
    with pytest.raises(ValueError, match="Unsupported GHCR image stack"):
        build_stack_images("core-factory", COMMIT, owner=OWNER, repo="software-factory")


def test_factory_cleanup_reclaims_only_the_factory_backend_and_dashboard_web_packages():
    script = factory_image_cleanup_script([])
    assert "        ghcr.io/*/software-factory-factory-backend:*|ghcr.io/*/software-factory-dashboard-web:*) ;;" in script


def test_cleanup_keeps_only_the_factory_backend_from_a_previous_source():
    previous = {
        "FACTORY_BACKEND_IMAGE": _ref("factory-backend", "sha-old"),
        "T3_HOST_IMAGE": _ref("t3-host", "sha-old"),
    }
    keep = keep_image_refs(COMMIT, previous, target_refs=[_ref("factory-backend", "sha-new")])
    assert keep == [_ref("factory-backend", "sha-new"), _ref("factory-backend", "sha-old")]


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
        "deployment-backend-api": "ghcr.io/acme/software-factory-deployment-backend-api",
        "deployment-backend-worker": "ghcr.io/acme/software-factory-deployment-backend-worker",
        "resources-web": "ghcr.io/acme/software-factory-resources-web",
        "environment-default": "docker.io/youngmahesh/software-factory-environment",
        "environment-modal": "docker.io/youngmahesh/software-factory-environment",
    }
    ghcr_names = [name for name in manifest["images"] if name.startswith(("factory", "t3", "resources", "deployment"))]
    assert {manifest["images"][name]["tag"] for name in ghcr_names} == {f"sha-{COMMIT}"}


def _build_facts(job: dict) -> set[tuple[str, str, str, str]]:
    """(component, context, Dockerfile, target) for each image a job builds, with matrix references resolved."""

    def resolve(value, item):
        match = re.fullmatch(r"\$\{\{ matrix\.([a-z]+) \}\}", str(value))
        return item[match.group(1)] if match else str(value)

    matrix = job.get("strategy", {}).get("matrix", {}).get("include") or [{}]
    build = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("docker/build-push-action"))
    artifact = next(s for s in job["steps"] if s.get("id") == "artifact")
    return {
        (resolve(artifact["env"]["COMPONENT"], item), *(resolve(build["with"][key], item)
                                                        for key in ("context", "file", "target")))
        for item in matrix
    }


def test_images_workflow_builds_each_stack_image_with_its_context_and_target():
    jobs = _workflow("images.yml")["jobs"]
    built = set()
    for name in ("dashboard", "core-factory", "resource-plane", "deployment-backend"):
        built |= _build_facts(jobs[name])
    assert built == {
        ("factory-backend", ".", "sandboxes/Dockerfile", "api"),
        ("t3-host", ".", "sandboxes/Dockerfile", "t3-host"),
        ("dashboard-web", "dashboard", "dashboard/Dockerfile", "runner"),
        ("resources-web", "resource-plane", "resource-plane/Dockerfile", "runner"),
        ("deployment-backend-api", ".", "deployment-backend/Dockerfile", "api"),
        ("deployment-backend-worker", ".", "deployment-backend/Dockerfile", "worker"),
    }


def test_images_workflow_accepts_seven_stack_choices_and_selects_jobs_by_stack():
    workflow = _workflow("images.yml")
    options = _triggers(workflow)["workflow_dispatch"]["inputs"]["stack"]["options"]
    assert set(options) == {
        "all", "dashboard", "resource-plane", "deployment-backend", "factory", "core-factory", "core-deployment",
    }
    selected = {
        job: set(re.findall(r"inputs\.stack == '([a-z-]+)'", workflow["jobs"][job]["if"]))
        for job in ("dashboard", "core-factory", "resource-plane", "deployment-backend", "environment")
    }
    assert selected == {
        "dashboard": {"all", "dashboard", "factory"},
        "core-factory": {"core-factory"},
        "resource-plane": {"all", "resource-plane"},
        "deployment-backend": {"all", "deployment-backend", "factory", "core-deployment"},
        "environment": {"all", "dashboard", "factory", "core-factory"},
    }


def test_images_workflow_environment_variants_keep_their_layers():
    variants = _workflow("images.yml")["jobs"]["environment"]["strategy"]["matrix"]["variant"]
    assert {(v["name"], v["layer"]) for v in variants} == {("default", ""), ("modal", "modal_tooling")}
