"""Deterministic Official Release deployment plan and image-variable helpers."""

from __future__ import annotations

import hashlib
from typing import Any

from ._models import DeploymentPlan, OfficialReleaseManifest

IMAGE_ENV_VARS: dict[str, str] = {
    "factory-backend": "FACTORY_BACKEND_IMAGE",
    "automation-worker": "FACTORY_AUTOMATION_WORKER_IMAGE",
    "automation-runtime": "FACTORY_AUTOMATION_BASE_IMAGE",
    "t3-host": "T3_HOST_IMAGE",
    "testing-runner": "FACTORY_TESTING_WORKER_IMAGE",
    "dashboard-web": "DASHBOARD_WEB_IMAGE",
    "deployer-web": "DEPLOYER_WEB_IMAGE",
    "deployment-backend-api": "DEPLOYMENT_BACKEND_API_IMAGE",
    "deployment-backend-worker": "DEPLOYMENT_BACKEND_WORKER_IMAGE",
    "resources-web": "RESOURCES_WEB_IMAGE",
}
ENVIRONMENT_COMPONENTS = ("environment-default", "environment-modal")


def _digest_hash(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def release_markers(manifest: OfficialReleaseManifest) -> dict[str, str]:
    images = manifest.images
    def component(name: str) -> str:
        return f"{name}:{images[name].reference}" if name in images else f"{name}:missing"
    return {
        "FACTORY_BACKEND_FINGERPRINT": _digest_hash(
            [component(name) for name in ("factory-backend", "automation-worker", "automation-runtime")]
        ),
        "FACTORY_DASHBOARD_WEB_FINGERPRINT": _digest_hash([component("dashboard-web")]),
        "DEPLOYMENT_BACKEND_FINGERPRINT": _digest_hash(
            [component(name) for name in ("deployment-backend-api", "deployment-backend-worker")]
        ),
        "FACTORY_DEPLOYER_WEB_FINGERPRINT": _digest_hash([component("deployer-web")]),
        "FACTORY_DASHBOARD_VERCEL_FINGERPRINT": _digest_hash([component("dashboard-web")]),
        "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": _digest_hash([component("deployer-web")]),
    }


def release_image_vars(manifest: OfficialReleaseManifest) -> dict[str, str]:
    return {env: manifest.images[component].reference for component, env in IMAGE_ENV_VARS.items()
            if component in manifest.images}


def release_fingerprint(manifest: OfficialReleaseManifest) -> str:
    parts = [f"{manifest.version}:{manifest.commit}"]
    for name in sorted(manifest.images):
        parts.append(f"{name}={manifest.images[name].reference}")
    return _digest_hash(parts)


def official_deployment_plan(manifest: OfficialReleaseManifest) -> dict[str, Any]:
    markers = release_markers(manifest)
    components: dict[str, dict[str, Any]] = {}
    images: dict[str, dict[str, Any]] = {}
    for name, image in manifest.images.items():
        digest = image.digest
        fingerprint = _digest_hash([f"{name}:{image.reference}"])
        components[name] = {
            "name": name,
            "kind": "environment" if name in ENVIRONMENT_COMPONENTS else "image",
            "package": image.repository.rsplit("/", 1)[-1],
            "env_var": IMAGE_ENV_VARS.get(name),
            "fingerprint": fingerprint,
            "tag": image.tag,
            "digest": digest,
            "reference": image.reference,
        }
        images[name] = {"repository": image.repository, "tag": image.tag, "digest": digest,
                        "reference": image.reference}
    plan = DeploymentPlan(
        release_version=manifest.version,
        commit=manifest.commit,
        components=components,
        groups={
            "factory-backend": markers["FACTORY_BACKEND_FINGERPRINT"],
            "factory-dashboard-web": markers["FACTORY_DASHBOARD_WEB_FINGERPRINT"],
            "deployment-backend": markers["DEPLOYMENT_BACKEND_FINGERPRINT"],
            "deployment-dashboard-fallback": markers["FACTORY_DEPLOYER_WEB_FINGERPRINT"],
            "vercel-dashboard": markers["FACTORY_DASHBOARD_VERCEL_FINGERPRINT"],
            "vercel-deployer": markers["FACTORY_DEPLOYER_VERCEL_FINGERPRINT"],
        },
        markers=markers,
        images=images,
    )
    return plan.model_dump()



def pick_release_images(manifest: OfficialReleaseManifest, components: tuple[str, ...]) -> dict[str, str]:
    return {
        env: manifest.images[component].reference
        for component, env in IMAGE_ENV_VARS.items()
        if component in components and component in manifest.images
    }
