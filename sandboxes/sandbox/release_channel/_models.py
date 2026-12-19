"""Typed Official Release Channel manifest and release selection models."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^v?[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")
_IMAGE_REPO_RE = re.compile(r"^(?:ghcr\.io|docker\.io)/[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")
_TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$")
_HTTP_RE = re.compile(r"^https?://[^\s]+$")


class ReleaseChannelError(RuntimeError):
    """Base failure for Official Release Channel operations."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class ReleaseUnavailable(ReleaseChannelError):
    """The Official Release Channel metadata or an artifact could not be reached."""


class ReleaseValidationError(ReleaseChannelError):
    """The release manifest or requested version is invalid."""


class ReleaseDowngradeError(ReleaseChannelError):
    """A consumer update may not move to an older Official Release."""


class ReleaseIntegrityError(ReleaseChannelError):
    """A manifest, archive, or image digest did not match its declared digest."""


class ReleaseImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository: str
    tag: str
    digest: str

    @field_validator("repository")
    @classmethod
    def _repository(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _IMAGE_REPO_RE.fullmatch(clean):
            raise ValueError("image repository must be a lowercase ghcr.io or docker.io reference")
        return clean

    @field_validator("tag")
    @classmethod
    def _tag(cls, value: str) -> str:
        clean = value.strip()
        if not _TAG_RE.fullmatch(clean):
            raise ValueError("image tag is invalid")
        return clean

    @field_validator("digest")
    @classmethod
    def _digest(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _DIGEST_RE.fullmatch(clean):
            raise ValueError("image digest must be sha256:<64 lowercase hex>")
        return clean

    @property
    def reference(self) -> str:
        return f"{self.repository}@{self.digest}"


class ReleaseSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    sha256: str
    filename: str | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        clean = value.strip()
        if not _HTTP_RE.fullmatch(clean):
            raise ValueError("source URL must be an anonymous http(s) URL")
        return clean

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _SHA256_RE.fullmatch(clean):
            raise ValueError("source sha256 must be 64 lowercase hex characters")
        return clean

    @field_validator("filename")
    @classmethod
    def _filename(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = value.strip()
        if not clean or "/" in clean or "\\" in clean or clean in {".", ".."}:
            raise ValueError("source filename must be a plain file name")
        return clean


class OfficialReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    channel: Literal["official"]
    version: str
    release_tag: str
    commit: str
    published_at: str
    source: ReleaseSource
    images: dict[str, ReleaseImage] = Field(min_length=1)
    notes_url: str | None = None

    @field_validator("version", "release_tag")
    @classmethod
    def _version(cls, value: str) -> str:
        clean = value.strip()
        if not _VERSION_RE.fullmatch(clean):
            raise ValueError("version must look like v1.2.3 or 1.2.3")
        return clean

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        clean = value.strip().lower()
        if not _COMMIT_RE.fullmatch(clean):
            raise ValueError("commit must be a full 40-character lowercase Git SHA")
        return clean

    @model_validator(mode="after")
    def _consistent(self) -> "OfficialReleaseManifest":
        if self.release_tag not in {self.version, f"official-{self.version}"}:
            raise ValueError("release_tag must match the manifest version")
        if self.notes_url and not _HTTP_RE.fullmatch(self.notes_url):
            raise ValueError("notes_url must be an http(s) URL")
        return self


class ReleaseSummary(BaseModel):
    version: str
    release_tag: str
    commit: str
    published_at: str
    manifest_url: str
    image_count: int = 0


class VerifiedRelease(BaseModel):
    manifest: OfficialReleaseManifest
    manifest_url: str
    fingerprint: str
    image_vars: dict[str, str]
    markers: dict[str, str]
    source_cached: bool = False


class DeploymentPlan(BaseModel):
    model_config = ConfigDict(extra="allow")

    version: int = 1
    official_release: bool = True
    release_version: str
    commit: str
    components: dict[str, dict] = Field(default_factory=dict)
    groups: dict[str, str] = Field(default_factory=dict)
    markers: dict[str, str] = Field(default_factory=dict)
    images: dict[str, dict] = Field(default_factory=dict)


def format_validation_error(exc: ValidationError) -> str:
    """A short, safe validation summary naming fields but never echoing secret or URL payloads."""
    parts = []
    for error in exc.errors()[:4]:
        location = ".".join(str(item) for item in error.get("loc", ())) or "manifest"
        parts.append(f"{location}: {error.get('msg', 'invalid')}")
    return "; ".join(parts) or "invalid release manifest"
