"""Deterministic Official Release deployment plan and image-variable helpers."""

from __future__ import annotations

import hashlib
from typing import Any

from sandbox.stack_images import ENVIRONMENT_COMPONENTS, IMAGE_ENV_VARS

from ._models import DeploymentPlan, OfficialReleaseManifest


def _digest_hash(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def release_markers(manifest: OfficialReleaseManifest) -> dict[str, str]:
    images = manifest.images
    def component(name: str) -> str:
        return f"{name}:{images[name].reference}" if name in images else f"{name}:missing"
    return {
        "FACTORY_BACKEND_FINGERPRINT": _digest_hash([component("factory-backend")]),
        # The Vercel dashboard releases from the verified source archive and pins no image (ADR 0218 amendment),
        # so the release commit is its marker: every release re-releases it, never skipping a change.
        "FACTORY_DASHBOARD_VERCEL_FINGERPRINT": _digest_hash([f"dashboard:{manifest.commit}"]),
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
            "vercel-dashboard": markers["FACTORY_DASHBOARD_VERCEL_FINGERPRINT"],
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
