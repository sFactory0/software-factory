"""Factory Feature registry: the ids, versions and recognized client libraries in app-template/features.json."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from sandbox.config import resolve_factory_root

REGISTRY_FILE = "features.json"
DEFAULT_SANDBOX_TEMPLATE_DIR = Path("/opt/app-template")
_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def _version_tuple(version: str) -> tuple[int, int, int] | None:
    match = _VERSION.fullmatch(version.strip())
    return tuple(int(part) for part in match.groups()) if match else None


class FeatureRegistryError(ValueError):
    """The feature registry is missing or malformed."""


@dataclass(frozen=True)
class RegisteredFeature:
    feature_id: str
    version: str
    package: str | None
    requires: tuple[str, ...]
    libraries: tuple[str, ...]
    payload: tuple[str, ...] = ()
    payload_introduced_in: dict[str, str] = field(default_factory=dict)
    # Project-relative files that prove a package-less feature (such as the mobile starter) is present.
    markers: tuple[str, ...] = ()
    source: str | None = None

    def payload_for(self, version: str) -> tuple[str, ...]:
        """The payload files the feature shipped at `version`, not the latest registry list.

        `payload` names the files of the registry version. A file listed in `payloadIntroducedIn` is absent from
        older package versions, so a project on an older release is checked against what that release shipped.
        """
        installed = _version_tuple(version)
        if installed is None or not self.payload_introduced_in:
            return self.payload
        chosen = []
        for path in self.payload:
            since = self.payload_introduced_in.get(path)
            since_version = _version_tuple(since) if since else None
            if since_version is None or installed >= since_version:
                chosen.append(path)
        return tuple(chosen)

    @property
    def alias(self) -> str | None:
        """The `@repo/<service>` name project source imports once the package is adopted (ADR 0137)."""
        if not self.package:
            return None
        return "@repo/" + self.package.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Distribution:
    """Where release tarballs live (ADR 0141 decision 2): a GitHub Release asset per feature version."""

    repository: str
    tag_template: str
    asset_template: str


@dataclass(frozen=True)
class FeatureRegistry:
    features: dict[str, RegisteredFeature]
    distribution: Distribution | None = None

    def tarball_url(self, feature_id: str, version: str) -> str | None:
        """The URL a project's `@repo/<name>` dependency has for this feature version, or None without a package."""
        feature = self.features.get(feature_id)
        if self.distribution is None or feature is None or feature.alias is None:
            return None
        name = feature.alias.rsplit("/", 1)[-1]
        fill = lambda template: template.replace("{name}", name).replace("{version}", version)  # noqa: E731
        return (f"https://github.com/{self.distribution.repository}/releases/download/"
                f"{fill(self.distribution.tag_template)}/{fill(self.distribution.asset_template)}")

    def __contains__(self, feature_id: object) -> bool:
        return feature_id in self.features

    def detectable(self) -> list[RegisteredFeature]:
        """Features whose use can be read from code: those that list recognized client libraries."""
        return [feature for feature in self.features.values() if feature.libraries]


def parse_registry(content: str) -> FeatureRegistry:
    try:
        raw = json.loads(content)
        features: dict[str, RegisteredFeature] = {}
        for feature_id, entry in raw["features"].items():
            features[str(feature_id)] = RegisteredFeature(
                feature_id=str(feature_id),
                version=str(entry["version"]),
                package=entry.get("package"),
                requires=tuple(entry.get("requires") or ()),
                libraries=tuple(entry.get("libraries") or ()),
                payload=tuple(entry.get("payload") or ()),
                markers=tuple(entry.get("markers") or ()),
                payload_introduced_in={
                    str(path): str(version)
                    for path, version in dict(entry.get("payloadIntroducedIn") or {}).items()
                },
                source=entry.get("source"),
            )
        for feature in features.values():
            unknown = set(feature.payload_introduced_in) - set(feature.payload)
            if unknown:
                raise FeatureRegistryError(
                    f"Feature '{feature.feature_id}' lists payloadIntroducedIn for files it does not ship: "
                    f"{', '.join(sorted(unknown))}."
                )
            invalid = [path for path, version in feature.payload_introduced_in.items()
                       if _version_tuple(str(version)) is None]
            if invalid:
                raise FeatureRegistryError(
                    f"Feature '{feature.feature_id}' has a non-semver payloadIntroducedIn version for "
                    f"{', '.join(sorted(invalid))}."
                )
        block = raw.get("distribution")
        distribution = Distribution(
            str(block["repository"]), str(block["tagTemplate"]), str(block["assetTemplate"]),
        ) if isinstance(block, dict) else None
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise FeatureRegistryError(f"Feature registry {REGISTRY_FILE} is malformed: {exc}") from exc
    if not features:
        raise FeatureRegistryError(f"Feature registry {REGISTRY_FILE} lists no features.")
    return FeatureRegistry(features, distribution)


def load_registry(template_dir: Path | None = None) -> FeatureRegistry:
    """Reads the registry from an explicit directory, APP_TEMPLATE_DIR, the factory root or the sandbox image."""
    candidates: list[Path] = []
    if template_dir is not None:
        candidates.append(template_dir)
    if os.environ.get("APP_TEMPLATE_DIR"):
        candidates.append(Path(os.environ["APP_TEMPLATE_DIR"]).expanduser())
    candidates.append(resolve_factory_root() / "app-template")
    candidates.append(DEFAULT_SANDBOX_TEMPLATE_DIR)
    for candidate in candidates:
        path = candidate / REGISTRY_FILE
        if path.is_file():
            registry = parse_registry(path.read_text(encoding="utf-8"))
            repository = os.environ.get("APP_TEMPLATE_REPOSITORY", "").strip()
            if repository and registry.distribution is not None:
                if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
                    raise FeatureRegistryError(
                        f"APP_TEMPLATE_REPOSITORY must be owner/repository, got {repository!r}."
                    )
                distribution = Distribution(
                    repository, registry.distribution.tag_template, registry.distribution.asset_template,
                )
                return FeatureRegistry(registry.features, distribution)
            return registry
    raise FileNotFoundError(
        f"Feature registry not found. Expected app-template/{REGISTRY_FILE} under the factory root, "
        f"APP_TEMPLATE_DIR, or {DEFAULT_SANDBOX_TEMPLATE_DIR}."
    )
