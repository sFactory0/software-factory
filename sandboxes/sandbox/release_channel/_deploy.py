"""Deployment-mode helpers shared by the deployment stack, workers, CLI, and onboarding."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sandbox.stack_images import CORE_DEPLOYMENT_IMAGES, CORE_FACTORY_IMAGES

from ._channel import OfficialReleaseChannel
from ._plan import (
    IMAGE_ENV_VARS,
    official_deployment_plan,
    pick_release_images,
    release_fingerprint,
    release_image_vars,
    release_markers,
)
from ._models import OfficialReleaseManifest, ReleaseChannelError

OFFICIAL_RELEASE_MODE = "official-release"
SOURCE_DEPLOYMENT_MODE = "source"
DEPLOYMENT_CHANNEL_ENV = "FACTORY_DEPLOYMENT_CHANNEL"
RELEASE_MANIFEST_URL_ENV = "FACTORY_RELEASE_MANIFEST_URL"


def deployment_channel(values: Mapping[str, str] | None = None) -> str:
    source = values if values is not None else {}
    raw = str(
        source.get(DEPLOYMENT_CHANNEL_ENV)
        or source.get("FACTORY_RELEASE_CHANNEL")
        or (__import__("os").environ.get(DEPLOYMENT_CHANNEL_ENV) or "")
        or (__import__("os").environ.get("FACTORY_RELEASE_CHANNEL") or "")
        or SOURCE_DEPLOYMENT_MODE
    ).strip().lower()
    if raw in {"official-release", "official", "consumer", "consumer-release"}:
        return OFFICIAL_RELEASE_MODE
    if raw in {"source", "contributor", "fork", "github", ""}:
        return SOURCE_DEPLOYMENT_MODE
    raise ReleaseChannelError(
        f"Unknown {DEPLOYMENT_CHANNEL_ENV} value '{raw}'. Use '{OFFICIAL_RELEASE_MODE}' or "
        f"'{SOURCE_DEPLOYMENT_MODE}'."
    )


def official_release_mode(values: Mapping[str, str] | None = None) -> bool:
    return deployment_channel(values) == OFFICIAL_RELEASE_MODE


def release_channel(values: Mapping[str, str] | None = None) -> OfficialReleaseChannel:
    source = values if values is not None else {}
    manifest_url = str(source.get(RELEASE_MANIFEST_URL_ENV) or "").strip() or None
    cache_dir = str(source.get("FACTORY_RELEASE_CACHE_DIR") or "").strip() or None
    return OfficialReleaseChannel(manifest_url=manifest_url, cache_dir=cache_dir)


def resolve_release_for_deployment(
    values: Mapping[str, str] | None = None,
    *,
    commit: str | None = None,
    version: str | None = None,
    channel: OfficialReleaseChannel | None = None,
    verify_images: bool = True,
    allow_downgrade: bool = False,
) -> Any:
    chan = channel or release_channel(values)
    current = None if allow_downgrade else chan.applied_version()
    if version and str(version).strip():
        requested = str(version).strip()
        baseline = current
        if baseline and requested in {baseline, baseline.removeprefix("v")}:
            baseline = None
        try:
            return chan.resolve(version=requested, verify_images=verify_images, current_version=baseline)
        except ReleaseChannelError:
            if commit:
                return chan.resolve(commit=commit, verify_images=verify_images, current_version=baseline)
            raise
    if commit and str(commit).strip():
        return chan.resolve(commit=str(commit).strip(), verify_images=verify_images, current_version=current)
    return chan.resolve(verify_images=verify_images, current_version=current)


def release_plan_for(manifest: OfficialReleaseManifest) -> dict[str, Any]:
    return official_deployment_plan(manifest)


def release_image_vars_for(release: Any, stack: str | None = None) -> dict[str, str]:
    manifest = release.manifest
    image_vars = release_image_vars(manifest)
    markers = release_markers(manifest)
    if stack == "core-factory":
        image_vars = pick_release_images(manifest, CORE_FACTORY_IMAGES)
    elif stack == "core-deployment":
        image_vars = pick_release_images(manifest, CORE_DEPLOYMENT_IMAGES)
    image_vars.update({key: markers[key] for key in markers if key not in image_vars})
    return image_vars


def release_source(values: Mapping[str, str] | None, release: Any, destination: Path) -> Path:
    channel = release_channel(values)
    return channel.fetch_source(release, destination)


def official_mode_env(values: Mapping[str, str] | None = None) -> dict[str, str]:
    result = {DEPLOYMENT_CHANNEL_ENV: OFFICIAL_RELEASE_MODE}
    source = values if values is not None else {}
    url = str(source.get(RELEASE_MANIFEST_URL_ENV) or "").strip()
    if url:
        result[RELEASE_MANIFEST_URL_ENV] = url
    return result
