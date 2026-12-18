"""Anonymous Official Release Channel: discovery, digest verification, caching, and safe updates."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable
from urllib.parse import quote, urlsplit

import httpx
from pydantic import ValidationError

from ._models import (
    OfficialReleaseManifest,
    ReleaseDowngradeError,
    ReleaseImage,
    ReleaseIntegrityError,
    ReleaseSummary,
    ReleaseUnavailable,
    ReleaseValidationError,
    VerifiedRelease,
    format_validation_error,
)
from shared.image._dockerfile import DEFAULT_DOCKERHUB_OWNER, published_repository
from shared.image._registry import RegistryError, is_docker_hub, published_digest

from ._plan import official_deployment_plan, release_fingerprint, release_image_vars, release_markers
from ._source import extract_archive, fetch_source_bytes, cache_archive

OFFICIAL_OWNER = "YoungMahesh"
OFFICIAL_REPO = "software-factory"
OFFICIAL_DOCKERHUB_OWNER = DEFAULT_DOCKERHUB_OWNER
DEFAULT_MANIFEST_URL = (
    f"https://github.com/{OFFICIAL_OWNER}/{OFFICIAL_REPO}/releases/latest/download/official-release.json"
)
DEFAULT_RELEASES_URL = (
    f"https://api.github.com/repos/{OFFICIAL_OWNER}/{OFFICIAL_REPO}/releases?per_page=20"
)
RELEASE_ASSET_NAME = "official-release.json"
IMAGE_MANIFEST_ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)

from ._plan import ENVIRONMENT_COMPONENTS, IMAGE_ENV_VARS
REQUIRED_RELEASE_IMAGES = tuple(IMAGE_ENV_VARS) + ENVIRONMENT_COMPONENTS
CORE_FACTORY_IMAGES = (
    "factory-backend", "automation-worker", "automation-runtime", "dashboard-web",
    "environment-default", "environment-modal",
)
CORE_DEPLOYMENT_IMAGES = ("deployment-backend-api", "deployment-backend-worker", "deployer-web")

_VERSION_CORE = re.compile(r"^v?([0-9]+)\.([0-9]+)\.([0-9]+)(?:[-+](.*))?$")
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024


def version_key(version: str) -> tuple[int, int, int, int, str]:
    match = _VERSION_CORE.fullmatch((version or "").strip())
    if not match:
        raise ReleaseValidationError(f"Invalid Official Release version '{version}'.")
    major, minor, patch = (int(match.group(index)) for index in (1, 2, 3))
    suffix = match.group(4) or ""
    # A final release sorts after its pre-releases of the same core version.
    return (major, minor, patch, 1 if not suffix else 0, suffix)


def default_cache_dir() -> Path:
    explicit = (os.environ.get("FACTORY_RELEASE_CACHE_DIR") or "").strip()
    if explicit:
        return Path(explicit).expanduser()
    data = (os.environ.get("FACTORY_DATA_DIR") or "").strip()
    root = Path(data).expanduser() if data else Path.home() / ".software-factory"
    return root / "release-cache"


def _digest_hash(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


class OfficialReleaseChannel:
    """Fetch and verify Official Release metadata and artifacts with no GitHub credential."""

    def __init__(
        self,
        *,
        manifest_url: str | None = None,
        releases_url: str | None = None,
        cache_dir: Path | str | None = None,
        fetch_bytes: Callable[..., bytes] | None = None,
        image_digest_checker: Callable[[ReleaseImage], bool] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        env = os.environ
        self.manifest_url = (manifest_url or env.get("FACTORY_RELEASE_MANIFEST_URL") or DEFAULT_MANIFEST_URL).strip()
        self.releases_url = (releases_url or env.get("FACTORY_RELEASES_URL") or DEFAULT_RELEASES_URL).strip()
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self._fetch_override = fetch_bytes
        self._image_digest_checker = image_digest_checker
        self._http_client = http_client

    # -- anonymous transport ------------------------------------------------------------------------------------
    def _fetch_bytes(self, url: str, *, max_bytes: int = _MAX_MANIFEST_BYTES) -> bytes:
        if self._fetch_override is not None:
            try:
                try:
                    data = self._fetch_override(url, max_bytes=max_bytes)
                except TypeError:
                    data = self._fetch_override(url)
            except ReleaseUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001 - one unavailable outcome for any transport failure
                raise ReleaseUnavailable(
                    f"Official Release Channel could not be reached ({exc.__class__.__name__})."
                ) from None
            if isinstance(data, str):
                data = data.encode("utf-8")
            if len(data) > max_bytes:
                raise ReleaseValidationError("The Official Release metadata or archive is larger than allowed.")
            return bytes(data)
        client = self._http_client
        own = client is None
        client = client or httpx.Client(timeout=30, follow_redirects=True)
        try:
            response = client.get(
                url,
                headers={"Accept": "application/octet-stream, application/octet-stream;q=0.9, */*;q=0.1",
                         "User-Agent": "software-factory-release-channel"},
            )
        except httpx.HTTPError as exc:
            raise ReleaseUnavailable(f"Official Release Channel could not be reached ({exc.__class__.__name__}).") from None
        finally:
            if own:
                client.close()
        if response.status_code != 200:
            raise ReleaseUnavailable(f"Official Release Channel returned HTTP {response.status_code} for {url}.")
        if len(response.content) > max_bytes:
            raise ReleaseValidationError("The Official Release metadata or archive is larger than allowed.")
        return response.content

    def _fetch_json(self, url: str) -> Any:
        raw = self._fetch_bytes(url, max_bytes=_MAX_MANIFEST_BYTES)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ReleaseValidationError("The Official Release metadata is not valid JSON.") from None

    # -- manifest cache -----------------------------------------------------------------------------------------
    def _cache_manifest(self, manifest: OfficialReleaseManifest, url: str) -> None:
        releases = self.cache_dir / "manifests"
        releases.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(manifest.model_dump(mode="json"), sort_keys=True).encode("utf-8")
        for name in (f"{manifest.version}.json", "latest.json"):
            target = releases / name
            temp = target.with_suffix(".tmp")
            temp.write_bytes(payload)
            temp.chmod(0o600)
            temp.replace(target)
        metadata = {"manifest_url": url, "version": manifest.version, "commit": manifest.commit,
                    "release_tag": manifest.release_tag}
        target = releases / "latest-url.json"
        target.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
        target.chmod(0o600)

    def _cached_manifest(self, *, version: str | None = None) -> tuple[OfficialReleaseManifest, str] | None:
        releases = self.cache_dir / "manifests"
        path = releases / (f"{version}.json" if version else "latest.json")
        if not path.is_file():
            return None
        try:
            manifest = OfficialReleaseManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, ValidationError):
            return None
        url = self.manifest_url
        latest_url = releases / "latest-url.json"
        if latest_url.is_file():
            try:
                url = str(json.loads(latest_url.read_text(encoding="utf-8")).get("manifest_url") or url)
            except (OSError, ValueError):
                pass
        return manifest, url

    def _validate_manifest(self, manifest: OfficialReleaseManifest) -> None:
        missing = [name for name in REQUIRED_RELEASE_IMAGES if name not in manifest.images]
        if missing:
            raise ReleaseValidationError(
                "The Official Release manifest is missing required images: " + ", ".join(missing) + "."
            )
        expected_prefix = f"ghcr.io/{OFFICIAL_OWNER.lower()}/{OFFICIAL_REPO.lower()}-"
        expected_env = published_repository(OFFICIAL_DOCKERHUB_OWNER)
        for name, image in manifest.images.items():
            if name in ENVIRONMENT_COMPONENTS:
                if image.repository != expected_env:
                    raise ReleaseValidationError(
                        f"Release image '{name}' does not use the official environment repository."
                    )
            elif not image.repository.startswith(expected_prefix):
                raise ReleaseValidationError(
                    f"Release image '{name}' does not use the official GHCR repository convention."
                )

    def fetch_manifest(
        self, *, version: str | None = None, url: str | None = None, allow_cache: bool = True
    ) -> tuple[OfficialReleaseManifest, str]:
        clean_version = (version or "").strip() or None
        if url is None:
            if clean_version:
                url = self._release_manifest_url(clean_version)
            else:
                url = self.manifest_url
        try:
            raw = self._fetch_json(url)
            try:
                manifest = OfficialReleaseManifest.model_validate(raw)
            except ValidationError as exc:
                raise ReleaseValidationError(
                    "Invalid Official Release manifest: " + format_validation_error(exc)
                ) from None
            self._validate_manifest(manifest)
            if clean_version and manifest.version != clean_version:
                raise ReleaseValidationError(
                    f"Official Release manifest named {manifest.version}, expected {clean_version}."
                )
            self._cache_manifest(manifest, url)
            return manifest, url
        except ReleaseUnavailable:
            if allow_cache:
                cached = self._cached_manifest(version=clean_version)
                if cached is not None:
                    self._validate_manifest(cached[0])
                    return cached
            raise

    def _release_manifest_url(self, version: str) -> str:
        return (
            f"https://github.com/{OFFICIAL_OWNER}/{OFFICIAL_REPO}/releases/download/"
            f"{quote(version, safe='')}/{RELEASE_ASSET_NAME}"
        )

    # -- release list -------------------------------------------------------------------------------------------
    def list_releases(self, *, limit: int = 20) -> list[ReleaseSummary]:
        try:
            raw = self._fetch_json(self.releases_url)
        except ReleaseUnavailable:
            cached = self._cached_summaries()
            if cached:
                return cached[:limit]
            raise
        if not isinstance(raw, list):
            raise ReleaseValidationError("The Official Release Channel releases response was not a list.")
        summaries: list[ReleaseSummary] = []
        for row in raw[:limit]:
            if not isinstance(row, dict) or row.get("draft"):
                continue
            tag = str(row.get("tag_name") or "").strip()
            asset_url = None
            for asset in row.get("assets") or []:
                if isinstance(asset, dict) and asset.get("name") == RELEASE_ASSET_NAME:
                    asset_url = str(asset.get("browser_download_url") or asset.get("url") or "").strip()
                    break
            manifest_url = asset_url or self._release_manifest_url(tag)
            try:
                manifest, served_url = self.fetch_manifest(url=manifest_url)
            except ReleaseUnavailable:
                cached = self._cached_manifest(version=tag)
                if cached is None:
                    continue
                manifest, served_url = cached
            except ReleaseValidationError:
                continue
            if manifest.release_tag != tag and tag:
                continue
            summaries.append(
                ReleaseSummary(
                    version=manifest.version,
                    release_tag=manifest.release_tag,
                    commit=manifest.commit,
                    published_at=manifest.published_at,
                    manifest_url=served_url,
                    image_count=len(manifest.images),
                )
            )
        summaries.sort(key=lambda item: version_key(item.version), reverse=True)
        self._cache_summaries(summaries)
        return summaries[:limit]

    def _cache_summaries(self, summaries: list[ReleaseSummary]) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_dir / "releases.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps([item.model_dump() for item in summaries], sort_keys=True), encoding="utf-8")
        temp.chmod(0o600)
        temp.replace(target)

    def _cached_summaries(self) -> list[ReleaseSummary]:
        target = self.cache_dir / "releases.json"
        if not target.is_file():
            return []
        try:
            rows = json.loads(target.read_text(encoding="utf-8"))
            return [ReleaseSummary.model_validate(row) for row in rows]
        except Exception:  # noqa: BLE001
            return []

    # -- verification -------------------------------------------------------------------------------------------
    def _verify_image_anonymous(self, image: ReleaseImage) -> None:
        if self._image_digest_checker is not None:
            ok = self._image_digest_checker(image)
            if not ok:
                raise ReleaseIntegrityError(
                    f"Official Release image {image.repository}@{image.digest} is not publicly pullable."
                )
            return
        if is_docker_hub(image.repository):
            try:
                served = published_digest(image.repository, image.digest, http_client=self._http_client)
            except RegistryError as exc:
                raise ReleaseUnavailable(
                    f"Docker Hub could not be reached to verify {image.repository} ({exc})."
                ) from None
            if served is None:
                raise ReleaseIntegrityError(
                    f"Official Release image {image.repository}@{image.digest} is not published or not public."
                )
            if served != image.digest:
                raise ReleaseIntegrityError(
                    f"Official Release image {image.repository} digest does not match the manifest."
                )
            return
        client = self._http_client
        own = client is None
        client = client or httpx.Client(timeout=30, follow_redirects=True)
        repository = image.repository.removeprefix("ghcr.io/")
        try:
            token_resp = client.get(
                f"https://ghcr.io/token?scope=repository:{repository}:pull&service=ghcr.io",
                headers={"User-Agent": "software-factory-release-channel"},
            )
            if token_resp.status_code != 200:
                raise ReleaseUnavailable(
                    f"GHCR anonymous token failed for {image.repository} (HTTP {token_resp.status_code})."
                )
            token = str(token_resp.json().get("token") or "")
            if not token:
                raise ReleaseUnavailable(f"GHCR returned no anonymous token for {image.repository}.")
            head = client.head(
                f"https://ghcr.io/v2/{repository}/manifests/{image.digest}",
                headers={"Authorization": f"Bearer {token}", "Accept": IMAGE_MANIFEST_ACCEPT,
                         "User-Agent": "software-factory-release-channel"},
            )
        except httpx.HTTPError as exc:
            raise ReleaseUnavailable(
                f"GHCR could not be reached to verify {image.repository} ({exc.__class__.__name__})."
            ) from None
        finally:
            if own:
                client.close()
        if head.status_code == 404:
            raise ReleaseIntegrityError(
                f"Official Release image {image.repository}@{image.digest} is not published or not public."
            )
        if head.status_code != 200:
            raise ReleaseUnavailable(
                f"GHCR answered HTTP {head.status_code} verifying {image.repository}@{image.digest}."
            )
        served = head.headers.get("docker-content-digest")
        if served and served.strip() != image.digest:
            raise ReleaseIntegrityError(
                f"Official Release image {image.repository} digest does not match the manifest."
            )

    def verify_release(self, manifest: OfficialReleaseManifest) -> None:
        self._validate_manifest(manifest)
        for name in REQUIRED_RELEASE_IMAGES:
            self._verify_image_anonymous(manifest.images[name])

    def resolve(
        self,
        *,
        version: str | None = None,
        commit: str | None = None,
        current_version: str | None = None,
        verify_images: bool = True,
        allow_cached: bool = True,
    ) -> VerifiedRelease:
        clean_commit = (commit or "").strip().lower() or None
        clean_version = (version or "").strip() or None
        if clean_commit and not re.fullmatch(r"[0-9a-f]{40}", clean_commit):
            raise ReleaseValidationError("An Official Release commit must be a full 40-character Git SHA.")
        manifest: OfficialReleaseManifest | None = None
        manifest_url = self.manifest_url
        if clean_version:
            manifest, manifest_url = self.fetch_manifest(version=clean_version, allow_cache=allow_cached)
        elif clean_commit:
            try:
                manifest, manifest_url = self.fetch_manifest(allow_cache=allow_cached)
                if manifest.commit != clean_commit:
                    manifest = None
            except ReleaseUnavailable:
                manifest = None
            if manifest is None:
                for summary in self.list_releases():
                    if summary.commit == clean_commit:
                        manifest, manifest_url = self.fetch_manifest(
                            version=summary.version, allow_cache=allow_cached
                        )
                        break
            if manifest is None:
                raise ReleaseValidationError(
                    f"No Official Release publishes commit {clean_commit[:12]}."
                )
        else:
            try:
                manifest, manifest_url = self.fetch_manifest(allow_cache=allow_cached)
            except ReleaseUnavailable:
                if not allow_cached:
                    raise
                latest = self._cached_manifest()
                if latest is None:
                    raise
                manifest, manifest_url = latest
        self._validate_manifest(manifest)
        if clean_commit and manifest.commit != clean_commit:
            raise ReleaseValidationError(
                f"Official Release {manifest.version} publishes commit {manifest.commit[:12]}, "
                f"not {clean_commit[:12]}."
            )
        baseline = (current_version or "").strip() or None
        if baseline:
            if version_key(manifest.version) < version_key(baseline):
                raise ReleaseDowngradeError(
                    f"Refusing to move from Official Release {baseline} down to {manifest.version}. "
                    "Use explicit rollback recovery on the Factory Host instead."
                )
        if verify_images:
            self.verify_release(manifest)
        return VerifiedRelease(
            manifest=manifest,
            manifest_url=manifest_url,
            fingerprint=release_fingerprint(manifest),
            image_vars=release_image_vars(manifest),
            markers=release_markers(manifest),
            source_cached=self._source_cached(manifest),
        )

    def _source_cached(self, manifest: OfficialReleaseManifest) -> bool:
        return (self.cache_dir / "archives" / f"{manifest.source.sha256}.archive").is_file()

    def fetch_source(self, release: VerifiedRelease, destination: Path) -> Path:
        manifest = release.manifest
        data = fetch_source_bytes(self._fetch_bytes, manifest.source, self.cache_dir)
        cache_archive(self.cache_dir, manifest.source, data)
        destination = Path(destination)
        if destination.exists() and any(destination.iterdir()):
            raise ReleaseValidationError(f"Release source destination is not empty: {destination}")
        extract_archive(data, destination)
        return destination

    # -- applied release state ----------------------------------------------------------------------------------
    def applied_release(self) -> dict[str, Any] | None:
        target = self.cache_dir / "applied.json"
        if not target.is_file():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def applied_version(self) -> str | None:
        applied = self.applied_release()
        version = str((applied or {}).get("version") or "").strip()
        return version or None

    def record_applied(self, release: VerifiedRelease) -> dict[str, Any]:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "version": release.manifest.version,
            "commit": release.manifest.commit,
            "release_tag": release.manifest.release_tag,
            "manifest_url": release.manifest_url,
            "fingerprint": release.fingerprint,
            "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        target = self.cache_dir / "applied.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        temp.chmod(0o600)
        temp.replace(target)
        return record
