"""Official Release Channel adapter for DeploymentRuntime (consumer deployment mode)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sandbox.release_channel import (
    official_release_mode,
    release_channel,
    release_image_vars_for,
    release_markers,
    release_plan_for,
)


def is_official(values: dict[str, str]) -> bool:
    return official_release_mode(values)


def _release(runtime, commit: str, *, verify_images: bool, enforce_downgrade: bool) -> Any:
    cache = getattr(runtime, "_release_cache", None)
    if cache is None:
        cache = {}
        runtime._release_cache = cache
    channel = release_channel(runtime.values)
    key = (commit, verify_images, enforce_downgrade)
    if key in cache:
        return cache[key]
    current = channel.applied_version() if enforce_downgrade else None
    release = channel.resolve(
        commit=commit, verify_images=verify_images, current_version=current, allow_cached=True
    )
    cache[key] = release
    return release


def checkout(runtime, path: Path, commit: str) -> Path:
    channel = release_channel(runtime.values)
    release = _release(runtime, commit, verify_images=False, enforce_downgrade=False)
    return channel.fetch_source(release, path)


def plan_artifacts(runtime, commit: str, checkout_root: Path) -> dict[str, Any]:
    release = _release(runtime, commit, verify_images=True, enforce_downgrade=True)
    plan = release_plan_for(release.manifest)
    plan["commit"] = commit
    runtime._plans[commit] = plan
    return plan


def ensure_images(runtime, commit: str, checkout_root: Path, plan=None) -> dict[str, str]:
    release = _release(runtime, commit, verify_images=True, enforce_downgrade=False)
    manifest = release.manifest
    image_vars = release_image_vars_for(release, stack="core-factory")
    markers = release_markers(manifest)
    artifacts = []
    outcomes = []
    for name, item in manifest.images.items():
        plan_entry = (runtime._plans.get(commit) or {}).get("components", {}).get(name, {})
        fingerprint = plan_entry.get("fingerprint") or item.digest
        artifacts.append({
            "component": name,
            "fingerprint": fingerprint,
            "digest": item.digest,
            "source_commit": manifest.commit,
            "reference": item.reference,
            "package": item.repository.rsplit("/", 1)[-1],
            "kind": "environment" if name.startswith("environment-") else "image",
            "release_version": manifest.version,
        })
        outcomes.append({
            "component": name,
            "action": "reused",
            "status": "passed",
            "fingerprint": fingerprint,
            "digest": item.digest,
            "source_commit": manifest.commit,
        })
    resolution = {
        "plan": runtime._plans.get(commit) or release_plan_for(manifest),
        "image_vars": image_vars,
        "artifacts": artifacts,
        "outcomes": outcomes,
        "built": [],
        "reused": sorted(manifest.images),
    }
    runtime._resolutions[commit] = resolution
    runtime._image_vars[commit] = image_vars
    runtime._component_commits[commit] = {name: manifest.commit for name in manifest.images}
    runtime.log(
        f"✓ Official Release {manifest.version} artifacts verified for {commit[:7]} "
        f"({len(manifest.images)} digest-pinned images)."
    )
    return image_vars


def image_vars(runtime, commit: str) -> dict[str, str]:
    existing = getattr(runtime, "_image_vars", {}).get(commit)
    if existing:
        return existing
    release = _release(runtime, commit, verify_images=False, enforce_downgrade=False)
    values = release_image_vars_for(release, stack="core-factory")
    runtime._image_vars[commit] = values
    return values


def record_applied(runtime, commit: str) -> None:
    release = _release(runtime, commit, verify_images=False, enforce_downgrade=False)
    release_channel(runtime.values).record_applied(release)
