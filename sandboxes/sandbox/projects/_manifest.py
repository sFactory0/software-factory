"""Project Feature Manifest schema and conditional Central Config Store updates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import yaml

from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreHTTPError,
    StoredCommit,
    StoredFile,
)

MANIFEST_SCHEMA_VERSION = 1
_REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_FEATURE_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_COMMIT_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_UNSET = object()


class ProjectManifestError(ValueError):
    """The project manifest is invalid or cannot safely be updated."""


class FeatureConflictError(ProjectManifestError):
    """A feature changed after the operation captured its expected value."""


@dataclass(frozen=True)
class ProjectManifest:
    schema_version: int
    features: dict[str, dict[str, Any]]


def validate_repo_name(repo: str) -> str:
    clean = repo.strip()
    if not _REPO_NAME.fullmatch(clean) or clean in (".", ".."):
        raise ProjectManifestError("Use a bare GitHub repository name without an owner or path.")
    return clean


def validate_feature_entry(feature_id: str, entry: dict[str, Any]) -> None:
    if not _FEATURE_ID.fullmatch(feature_id):
        raise ProjectManifestError(f"Invalid factory feature identifier: {feature_id!r}")
    if not isinstance(entry, dict):
        raise ProjectManifestError(f"Feature '{feature_id}' must have a mapping value.")
    if feature_id == "app-template":
        version = entry.get("version")
        commit = entry.get("verified_commit")
        if not isinstance(version, str) or not _SEMVER.fullmatch(version):
            raise ProjectManifestError("App Template feature requires a major.minor.patch version.")
        if not isinstance(commit, str) or not _COMMIT_SHA.fullmatch(commit):
            raise ProjectManifestError("App Template feature requires a full verified commit SHA.")


def parse_manifest(content: bytes) -> ProjectManifest:
    try:
        raw = yaml.safe_load(content.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ProjectManifestError(f"Project Feature Manifest is not valid UTF-8 YAML: {exc}") from exc
    if (not isinstance(raw, dict) or type(raw.get("schema_version")) is not int
            or raw.get("schema_version") != MANIFEST_SCHEMA_VERSION):
        raise ProjectManifestError(f"Project Feature Manifest must use schema_version: {MANIFEST_SCHEMA_VERSION}.")
    features = raw.get("features")
    if not isinstance(features, dict):
        raise ProjectManifestError("Project Feature Manifest 'features' must be a mapping.")
    clean_features: dict[str, dict[str, Any]] = {}
    for feature_id, entry in features.items():
        if not isinstance(feature_id, str) or not isinstance(entry, dict):
            raise ProjectManifestError("Each feature must have a stable string identifier and mapping value.")
        validate_feature_entry(feature_id, entry)
        clean_features[feature_id] = entry
    return ProjectManifest(MANIFEST_SCHEMA_VERSION, clean_features)


def serialize_manifest(features: dict[str, dict[str, Any]]) -> bytes:
    for feature_id, entry in features.items():
        validate_feature_entry(feature_id, entry)
    data = {"schema_version": MANIFEST_SCHEMA_VERSION, "features": features}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")


class ProjectManifestStore:
    """Registers Factory Projects and merges independent feature updates with CAS writes."""

    def __init__(self, store: CentralConfigStore):
        self.store = store

    @staticmethod
    def path(repo: str) -> str:
        return f"projects/{validate_repo_name(repo)}/features.yml"

    def read(self, repo: str) -> tuple[StoredFile | None, ProjectManifest | None]:
        stored = self.store.read(self.path(repo))
        return stored, parse_manifest(stored.content) if stored else None

    def register(self, repo: str, *, initial_feature: tuple[str, dict[str, Any]] | None = None) -> StoredCommit | None:
        """Create an empty inventory, or register a new project with its first feature."""
        path = self.path(repo)
        stored, manifest = self.read(repo)
        if stored:
            if initial_feature is None:
                return None
            feature_id, entry = initial_feature
            self.set_feature(repo, feature_id, entry, expected_value=(manifest.features.get(feature_id)))
            return None
        features = {}
        if initial_feature:
            feature_id, entry = initial_feature
            validate_feature_entry(feature_id, entry)
            features[feature_id] = entry
        try:
            return self.store.write(path, serialize_manifest(features), f"Register factory project {repo}")
        except ConfigStoreHTTPError as exc:
            if not exc.creation_collision:
                raise
            current, current_manifest = self.read(repo)
            if current is None or current_manifest is None:
                raise
            if initial_feature is None or current_manifest.features.get(initial_feature[0]) == initial_feature[1]:
                return None
            self.set_feature(repo, initial_feature[0], initial_feature[1], expected_value=None)
            return None

    def set_feature(
        self,
        repo: str,
        feature_id: str,
        entry: dict[str, Any],
        *,
        expected_value: dict[str, Any] | None | object = _UNSET,
        attempts: int = 5,
    ) -> StoredCommit | None:
        """Conditionally update one feature, merging concurrent changes to other features."""
        validate_feature_entry(feature_id, entry)
        stored, manifest = self.read(repo)
        if stored is None or manifest is None:
            raise ProjectManifestError(f"Factory Project '{repo}' is not connected; run projects connect first.")
        expected = manifest.features.get(feature_id) if expected_value is _UNSET else expected_value

        for _ in range(attempts):
            current_value = manifest.features.get(feature_id)
            if current_value == entry:
                return None
            if current_value != expected:
                raise FeatureConflictError(f"Factory Feature '{feature_id}' changed concurrently; inspect the manifest and retry.")
            updated = dict(manifest.features)
            updated[feature_id] = entry
            try:
                return self.store.write(
                    self.path(repo), serialize_manifest(updated),
                    f"Record factory feature {feature_id} for {repo}", expected_sha=stored.sha,
                )
            except ConfigStoreHTTPError as exc:
                if exc.status != 409 and not exc.creation_collision:
                    raise
                stored, manifest = self.read(repo)
                if stored is None or manifest is None:
                    raise ProjectManifestError(f"Factory Project '{repo}' registration was removed during update.") from exc
        raise ProjectManifestError("Project Feature Manifest kept changing; retry after other updates finish.")

    def apply_receipt(self, repo: str, feature_id: str | None, entry: dict[str, Any] | None,
                      expected_value: dict[str, Any] | None) -> None:
        """Complete a saved registration or feature write without repeating project work."""
        stored, manifest = self.read(repo)
        if feature_id is None:
            if stored is None:
                self.register(repo)
            return
        if entry is None:
            raise ProjectManifestError("Retry receipt is missing its feature entry.")
        if stored is None:
            self.register(repo, initial_feature=(feature_id, entry))
            return
        if manifest is None:
            raise ProjectManifestError("Existing Project Feature Manifest could not be parsed.")
        current_value = manifest.features.get(feature_id)
        if current_value == entry:
            return
        self.set_feature(repo, feature_id, entry, expected_value=expected_value)
