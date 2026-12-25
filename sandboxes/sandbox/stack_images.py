"""The Factory's stack images, declared once (ADR 0148 decision 1).

The Official Release Channel, the GHCR resolver, the artifact planner, the publisher and the Factory Host cleanup read
these tables instead of keeping copies. The module is stdlib-only: ``images.yml`` runs
``sandboxes/sandbox/deployments/_artifacts.py`` as a script before any install, and that script imports this module.
Workflow YAML stays literal (ADR 0148 decision 2); ``tests/test_stack_image_workflows.py`` checks it against these tables.
"""

from __future__ import annotations

from dataclasses import dataclass

_BACKEND_INPUTS = ("pyproject.toml", "readme.md", "sandboxes")
_DEPLOYMENT_BACKEND_IMAGES = ("deployment-backend-api", "deployment-backend-worker")


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    package: str
    kind: str  # "image" built from the checkout, "environment" shared Docker Hub image, or "source" released from source
    env_var: str | None
    context: str
    dockerfile: str | None
    target: str | None
    inputs: tuple[str, ...]  # paths whose content feeds the input-addressed fingerprint


COMPONENTS: tuple[ComponentSpec, ...] = (
    ComponentSpec("factory-backend", "software-factory-factory-backend", "image", "FACTORY_BACKEND_IMAGE",
                  ".", "sandboxes/Dockerfile", "api", _BACKEND_INPUTS),
    ComponentSpec("t3-host", "software-factory-t3-host", "image", "T3_HOST_IMAGE",
                  ".", "sandboxes/Dockerfile", "t3-host", _BACKEND_INPUTS),
    ComponentSpec("dashboard-web", "software-factory-dashboard-web", "image", "DASHBOARD_WEB_IMAGE",
                  "dashboard", "dashboard/Dockerfile", "runner", ("dashboard",)),
    ComponentSpec("deployment-backend-api", "software-factory-deployment-backend-api", "image",
                  "DEPLOYMENT_BACKEND_API_IMAGE", ".", "deployment-backend/Dockerfile", "api", _BACKEND_INPUTS),
    ComponentSpec("deployment-backend-worker", "software-factory-deployment-backend-worker", "image",
                  "DEPLOYMENT_BACKEND_WORKER_IMAGE", ".", "deployment-backend/Dockerfile", "worker", _BACKEND_INPUTS),
    ComponentSpec("resources-web", "software-factory-resources-web", "image", "RESOURCES_WEB_IMAGE",
                  "resource-plane", "resource-plane/Dockerfile", "runner", ("resource-plane",)),
    ComponentSpec("environment-default", "software-factory-environment", "environment", None, ".", None, None, ()),
    ComponentSpec("environment-modal", "software-factory-environment", "environment", None, ".", None, None, ()),
)
COMPONENTS_BY_NAME: dict[str, ComponentSpec] = {item.name: item for item in COMPONENTS}
ENVIRONMENT_COMPONENTS = ("environment-default", "environment-modal")
# The Vercel Deployment Dashboard builds no image; its marker fingerprints these inputs instead.
DEPLOYER_SOURCE = ComponentSpec("vercel-deployer", "", "source", None, "", None, None, ("dashboard-deployer",))

# Official Release Channel (ADR 0218): the GHCR stack images in manifest order, the environment variable each one
# carries, and the seven-image set the manifest must hold (ADR 0215, ADR 0221, ADR 0225). dashboard-web is built and
# published for the Installed Local Factory but sits outside that set.
RELEASE_IMAGES = ("factory-backend", "t3-host", "deployment-backend-api", "deployment-backend-worker", "resources-web")
IMAGE_ENV_VARS: dict[str, str | None] = {name: COMPONENTS_BY_NAME[name].env_var for name in RELEASE_IMAGES}
OFFICIAL_RELEASE_IMAGES = (*RELEASE_IMAGES, *ENVIRONMENT_COMPONENTS)

# Core stacks deployed through the Official Release Channel (release_channel/_deploy.py), with their deployment groups.
CORE_FACTORY_IMAGES = ("factory-backend", "environment-default", "environment-modal")
CORE_DEPLOYMENT_IMAGES = _DEPLOYMENT_BACKEND_IMAGES
CORE_FACTORY_GROUPS = ("factory-backend", "vercel-dashboard")
CORE_DEPLOYMENT_GROUPS = ("deployment-backend", "vercel-deployer")

# GHCR resolution stacks (deployments/_ghcr.py) and the images each resolves to sha-<commit> references. core-factory
# and core-deployment are not GHCR stacks: they resolve through the Official Release Channel instead.
_DASHBOARD_IMAGES = ("factory-backend", "t3-host")
GHCR_STACKS: dict[str, tuple[str, ...]] = {
    "dashboard": _DASHBOARD_IMAGES,
    "resource-plane": ("resources-web",),
    "deployment-backend": _DEPLOYMENT_BACKEND_IMAGES,
    "factory": (*_DASHBOARD_IMAGES, *_DEPLOYMENT_BACKEND_IMAGES),
}

# Factory Host image cleanup (deployments/_host_storage.py): the packages whose unused tags it reclaims, and the
# environment variables whose pinned references it keeps. Resources Dashboard, Deployment Backend and T3 host keep their tags.
FACTORY_CLEANUP_PACKAGES = ("factory-backend", "dashboard-web")
FACTORY_CLEANUP_ENV_VARS = (COMPONENTS_BY_NAME["factory-backend"].env_var,)

# Installed Local Factory promotion (images-release.yml, ADR 0209): images promoted from sha-<commit> to a version tag.
LOCAL_FACTORY_PROMOTED_IMAGES = ("factory-backend", "dashboard-web")

# Container Images workflow (images.yml): the stack choices it accepts, the stacks each job runs for, and the images
# each build job builds.
CI_STACK_OPTIONS = (
    "all", "dashboard", "resource-plane", "deployment-backend", "factory", "core-factory", "core-deployment",
)
CI_JOB_STACKS: dict[str, tuple[str, ...]] = {
    "dashboard": ("all", "dashboard", "factory"),
    "core-factory": ("core-factory",),
    "resource-plane": ("all", "resource-plane"),
    "deployment-backend": ("all", "deployment-backend", "factory", "core-deployment"),
    "environment": ("all", "dashboard", "factory", "core-factory"),
}
CI_JOB_IMAGES: dict[str, tuple[str, ...]] = {
    "dashboard": ("factory-backend", "t3-host", "dashboard-web"),
    "core-factory": ("factory-backend",),
    "resource-plane": ("resources-web",),
    "deployment-backend": _DEPLOYMENT_BACKEND_IMAGES,
}
