"""The Factory's stack images, declared once (ADR 0148 decision 1).

The Official Release Channel, the GHCR resolver, the artifact planner and the publisher read these tables instead of
keeping copies. The module is stdlib-only: ``images.yml`` runs
``sandboxes/sandbox/deployments/_artifacts.py`` as a script before any install, and that script imports this module.
Workflow YAML stays literal (ADR 0148 decision 2); ``tests/test_stack_image_workflows.py`` checks it against these tables.
"""

from __future__ import annotations

from dataclasses import dataclass

_BACKEND_INPUTS = ("pyproject.toml", "requirements-host.lock", "readme.md", "sandboxes")


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    package: str
    kind: str  # "image" built from the checkout, "environment" shared Docker Hub image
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
    ComponentSpec("resources-web", "software-factory-resources-web", "image", "RESOURCES_WEB_IMAGE",
                  "resource-plane", "resource-plane/Dockerfile", "runner", ("resource-plane",)),
    ComponentSpec("environment-default", "software-factory-environment", "environment", None, ".", None, None, ()),
    ComponentSpec("environment-modal", "software-factory-environment", "environment", None, ".", None, None, ()),
)
COMPONENTS_BY_NAME: dict[str, ComponentSpec] = {item.name: item for item in COMPONENTS}
ENVIRONMENT_COMPONENTS = ("environment-default", "environment-modal")

# Official Release Channel (ADR 0218): the GHCR stack images in manifest order, the environment variable each one
# carries, and the five-image set the manifest must hold (ADR 0215, ADR 0221, ADR 0225). dashboard-web is built and
# published for the Installed Local Factory but sits outside that set.
RELEASE_IMAGES = ("factory-backend", "t3-host", "resources-web")
IMAGE_ENV_VARS: dict[str, str | None] = {name: COMPONENTS_BY_NAME[name].env_var for name in RELEASE_IMAGES}
OFFICIAL_RELEASE_IMAGES = (*RELEASE_IMAGES, *ENVIRONMENT_COMPONENTS)

# The Core Factory Stack deployment through the Official Release Channel.
CORE_FACTORY_IMAGES = ("factory-backend", "environment-default", "environment-modal")
CORE_FACTORY_GROUPS = ("factory-backend", "vercel-dashboard")

# GHCR resolution stacks (deployments/_ghcr.py) and the images each resolves to sha-<commit> references. core-factory
# is not a GHCR stack: it resolves through the Official Release Channel instead.
_DASHBOARD_IMAGES = ("factory-backend", "t3-host")
GHCR_STACKS: dict[str, tuple[str, ...]] = {
    "dashboard": _DASHBOARD_IMAGES,
    "resource-plane": ("resources-web",),
}

# Installed Local Factory promotion (images-release.yml, ADR 0209): images promoted from sha-<commit> to a version tag.
LOCAL_FACTORY_PROMOTED_IMAGES = ("factory-backend", "dashboard-web")

# Container Images workflow (images.yml): the stack choices it accepts, the stacks each job runs for, and the images
# each build job builds.
CI_STACK_OPTIONS = (
    "all", "dashboard", "resource-plane", "factory", "core-factory",
)
CI_JOB_STACKS: dict[str, tuple[str, ...]] = {
    "dashboard": ("all", "dashboard", "factory"),
    "core-factory": ("core-factory",),
    "resource-plane": ("all", "resource-plane"),
    "environment": ("all", "dashboard", "factory", "core-factory"),
}
CI_JOB_IMAGES: dict[str, tuple[str, ...]] = {
    "dashboard": ("factory-backend", "t3-host", "dashboard-web"),
    "core-factory": ("factory-backend",),
    "resource-plane": ("resources-web",),
}
