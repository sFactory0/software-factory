"""Which features `verify` records, and the version each has actually applied (ADR 0135 decision 2).

The recorded version is the one installed in the project, which is what `sync` reads from `node_modules`, never
the registry's newer one for a project that is behind. The registry holds only each feature's latest version, so a
version counts as one it knows when it is a plain `major.minor.patch`, is not newer than the registry's, and the
project's dependency line is exactly the release tarball URL the registry computes for it (ADR 0141 decision 2).

A package-less feature (`mobile`, `agent-skills`) is verified by its registry `markers`: project-relative files the
starter writes when the feature is adopted. Its version is the one already recorded for the project, or the
registry's when the feature is verified for the first time.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sandbox.projects._registry import FeatureRegistry, RegisteredFeature
from sandbox.projects._scan import DEPENDENCY_SECTIONS
from sandbox.projects._sync import InstalledPackage
from sandbox.projects._verify_report import VerifyFailure

_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


@dataclass(frozen=True)
class FeatureTarget:
    feature_id: str
    version: str


def check_request(requested: Sequence[str], registry: FeatureRegistry) -> list[str]:
    """The requested ids without repeats; one that is unknown or has nothing to install or inspect is refused."""
    features = list(dict.fromkeys(item.strip() for item in requested))
    for feature_id in features:
        entry = registry.features.get(feature_id)
        if entry is None:
            raise VerifyFailure("request", f"'{feature_id}' is not a factory feature. Known: {', '.join(registry.features)}.")
        if entry.alias is None and not entry.markers:
            raise VerifyFailure(
                "request",
                f"'{feature_id}' has no package and no presence markers, so there is no installed version to verify or record.",
            )
    return features


def missing_markers(checkout: Path, feature: RegisteredFeature) -> list[str]:
    """The registry markers a package-less feature needs that the checkout does not have."""
    return [marker for marker in feature.markers if not (checkout / marker).exists()]


def present_features(registry: FeatureRegistry, checkout: Path) -> dict[str, str]:
    """Package-less features whose markers are present, with the registry version as their first claim."""
    return {
        feature_id: feature.version
        for feature_id, feature in registry.features.items()
        if feature.alias is None and feature.markers and not missing_markers(checkout, feature)
    }


def _marker_target(feature_id: str, feature: RegisteredFeature, checkout: Path,
                   recorded: Mapping[str, Mapping[str, Any]]) -> FeatureTarget:
    missing = missing_markers(checkout, feature)
    if missing:
        state = "is recorded" if feature_id in recorded else "has no installed package"
        raise VerifyFailure(
            "features",
            f"{feature_id} {state} and is verified from its presence markers, but these are missing: "
            f"{', '.join(missing)}. Restore the adopted content, or pass the features you intended to verify.",
        )
    entry = recorded.get(feature_id) or {}
    version = str(entry.get("version") or feature.version)
    if not _SEMVER.fullmatch(version):
        raise VerifyFailure("features", f"{feature_id} has recorded version {version!r}, not major.minor.patch.")
    return FeatureTarget(feature_id, version)


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _declared_specs(checkout: Path, package: InstalledPackage) -> set[str]:
    specs: set[str] = set()
    for where in package.declared_in:
        try:
            data = json.loads((checkout / where / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise VerifyFailure("features", f"Cannot read {where}/package.json: {exc}") from None
        for section in DEPENDENCY_SECTIONS:
            block = data.get(section)
            if isinstance(block, dict) and package.alias in block:
                specs.add(str(block[package.alias]))
    return specs


def select_targets(
    requested: Sequence[str], packages: Sequence[InstalledPackage], registry: FeatureRegistry, checkout: Path,
    *, recorded: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[FeatureTarget]:
    """The features to verify and their installed versions.

    With none requested, every installed factory package plus every package-less feature already recorded for the
    project. A package-less feature is included only when its presence markers exist, so a recorded marker feature
    whose content was removed fails with the missing paths instead of silently staying verified.
    """
    recorded = recorded or {}
    installed = {package.feature_id: package for package in packages}
    if requested:
        missing = [feature for feature in requested
                   if feature not in installed and registry.features[feature].alias is not None]
        if missing:
            raise VerifyFailure("features", f"{', '.join(missing)} not installed in the project: no `@repo/<service>` "
                                "dependency of the factory's package resolves in node_modules.")
        chosen = list(requested)
    else:
        chosen = [feature for feature in registry.features if feature in installed]
        chosen += [feature for feature, entry in registry.features.items()
                   if feature not in installed and entry.markers and feature in recorded]
        if not chosen:
            raise VerifyFailure("features", "The project has no factory packages installed, so there is nothing to record.")
    targets: list[FeatureTarget] = []
    for feature_id in chosen:
        feature = registry.features[feature_id]
        if feature_id not in installed:
            targets.append(_marker_target(feature_id, feature, checkout, recorded))
            continue
        package = installed[feature_id]
        version, latest = package.version, feature.version
        if not _SEMVER.fullmatch(version):
            raise VerifyFailure("features", f"{package.alias} has installed version {version!r}, not major.minor.patch.")
        if _key(version) > _key(latest):
            raise VerifyFailure("features", f"{package.alias} {version} is newer than the registry's {latest}; "
                                "update this factory checkout before verifying it.")
        expected = registry.tarball_url(feature_id, version)
        if expected is None:
            raise VerifyFailure("features", "The registry has no `distribution` block, so installed versions cannot be checked.")
        specs = _declared_specs(checkout, package)
        if specs != {expected}:
            raise VerifyFailure("features", f"{package.alias} {version} is not the factory's release: its dependency line "
                                f"must be exactly {expected}.")
        targets.append(FeatureTarget(feature_id, version))
    return targets
