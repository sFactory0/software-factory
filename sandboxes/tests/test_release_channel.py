"""Official Release Channel: anonymous discovery, digest pinning, safe updates, and source verification."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import tarfile
import zipfile

import pytest

from sandbox.release_channel import (
    CORE_DEPLOYMENT_IMAGES,
    CORE_FACTORY_IMAGES,
    IMAGE_ENV_VARS,
    OfficialReleaseChannel,
    OfficialReleaseManifest,
    ReleaseDowngradeError,
    ReleaseImage,
    ReleaseIntegrityError,
    ReleaseUnavailable,
    ReleaseValidationError,
    deployment_channel,
    official_mode_env,
    official_release_mode,
    release_image_vars_for,
    release_markers,
    release_plan_for,
    version_key,
)
from sandbox.release_channel._source import extract_archive

pytestmark = pytest.mark.slow_sandbox


COMMIT_OLD = "a" * 40
COMMIT_NEW = "b" * 40


def _source_archive(files: dict[str, bytes] | None = None) -> tuple[bytes, str]:
    files = files or {
        "README.md": b"factory\n",
        "deployment-backend/compose.yml": b"services: {}\n",
        "sandbox/script.sh": b"#!/bin/sh\necho ok\n",
    }
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(f"software-factory/{name}")
            info.size = len(content)
            if name.endswith(".sh"):
                info.mode = 0o755
            archive.addfile(info, io.BytesIO(content))
    data = buffer.getvalue()
    return data, hashlib.sha256(data).hexdigest()


def _manifest_payload(version="v1.2.3", commit=COMMIT_NEW, source_sha="0" * 64, **overrides):
    images = {}
    for component in (
        "factory-backend", "t3-host",
        "deployment-backend-api", "deployment-backend-worker", "resources-web",
    ):
        repository = (
            "ghcr.io/youngmahesh/software-factory-resources-web"
            if component == "resources-web"
            else f"ghcr.io/youngmahesh/software-factory-{component}"
        )
        images[component] = {
            "repository": repository, "tag": f"sha-{commit}", "digest": "sha256:" + "1" * 64,
        }
    for component in ("environment-default", "environment-modal"):
        images[component] = {
            "repository": "docker.io/youngmahesh/software-factory-environment",
            "tag": f"env-{component}", "digest": "sha256:" + "2" * 64,
        }
    payload = {
        "schema_version": 1,
        "channel": "official",
        "version": version,
        "release_tag": version,
        "commit": commit,
        "published_at": "2026-12-16T00:00:00Z",
        "source": {
            "url": "https://example.com/source.tar.gz",
            "sha256": source_sha,
            "filename": "source.tar.gz",
        },
        "images": images,
    }
    payload.update(overrides)
    return payload


def _channel(tmp_path, payloads: dict[str, bytes], *, digest_ok=True):
    requested: list[str] = []

    def fetch(url: str, max_bytes: int = 0) -> bytes:
        requested.append(url)
        if url not in payloads:
            raise OSError("offline")
        return payloads[url]

    checked: list[ReleaseImage] = []

    def checker(image: ReleaseImage) -> bool:
        checked.append(image)
        return digest_ok

    channel = OfficialReleaseChannel(
        manifest_url="https://example.com/latest.json",
        releases_url="https://example.com/releases.json",
        cache_dir=tmp_path / "cache",
        fetch_bytes=fetch,
        image_digest_checker=checker,
    )
    channel.requested = requested  # type: ignore[attr-defined]
    channel.checked = checked  # type: ignore[attr-defined]
    return channel


def test_manifest_requires_official_channel_digests_and_full_commit():
    payload = _manifest_payload()
    assert OfficialReleaseManifest.model_validate(payload).version == "v1.2.3"
    for field, bad in (("channel", "fork"), ("schema_version", 2), ("commit", "short"), ("version", "latest")):
        broken = dict(payload)
        broken[field] = bad
        with pytest.raises(Exception):
            OfficialReleaseManifest.model_validate(broken)
    broken = json.loads(json.dumps(payload))
    broken["images"]["factory-backend"]["digest"] = "sha256:abc"
    with pytest.raises(Exception):
        OfficialReleaseManifest.model_validate(broken)
    broken = json.loads(json.dumps(payload))
    broken["images"]["factory-backend"]["repository"] = "example.com/evil/app"
    with pytest.raises(Exception):
        OfficialReleaseManifest.model_validate(broken)


def test_resolve_fetches_latest_anonymously_verifies_every_image_and_pins_digest(tmp_path):
    payload = _manifest_payload()
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(payload).encode()})
    verified = channel.resolve(verify_images=True)

    assert verified.manifest.commit == COMMIT_NEW
    assert verified.manifest_url == "https://example.com/latest.json"
    assert len(channel.checked) == 7
    assert verified.image_vars["FACTORY_BACKEND_IMAGE"] == (
        "ghcr.io/youngmahesh/software-factory-factory-backend@sha256:" + "1" * 64
    )
    assert verified.image_vars["RESOURCES_WEB_IMAGE"] == (
        "ghcr.io/youngmahesh/software-factory-resources-web@sha256:" + "1" * 64
    )
    assert all(":" not in ref.split("@")[0].split("ghcr.io/")[1] for ref in verified.image_vars.values())
    assert verified.markers == release_markers(verified.manifest)
    assert "FACTORY_BACKEND_FINGERPRINT" in verified.markers
    assert len(verified.fingerprint) == 64


def test_missing_or_private_image_digest_fails_closed(tmp_path):
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(_manifest_payload()).encode()}, digest_ok=False)
    with pytest.raises(ReleaseIntegrityError, match="not publicly pullable"):
        channel.resolve(verify_images=True)


def test_release_requires_every_core_manifest_image(tmp_path):
    payload = _manifest_payload()
    del payload["images"]["factory-backend"]
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(payload).encode()})
    with pytest.raises(ReleaseValidationError, match="missing required images"):
        channel.resolve(verify_images=True)


def test_manifest_without_retired_dashboard_images_is_the_required_seven(tmp_path):
    # ADR 0215 / 0218 amendments: dashboard-web and deployer-web are not required by a consumer any more.
    payload = _manifest_payload()
    assert "dashboard-web" not in payload["images"] and "deployer-web" not in payload["images"]
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(payload).encode()})
    assert channel.resolve(verify_images=False).manifest.version == "v1.2.3"


def test_legacy_nine_image_manifest_still_validates_for_consumers(tmp_path):
    # A release published before the 7-image contract still carries the two retired images; it must still resolve.
    payload = _manifest_payload()
    payload["images"]["dashboard-web"] = {
        "repository": "ghcr.io/youngmahesh/software-factory-dashboard-web", "tag": "sha-" + COMMIT_NEW,
        "digest": "sha256:" + "3" * 64,
    }
    payload["images"]["deployer-web"] = {
        "repository": "ghcr.io/youngmahesh/software-factory-deployer-web", "tag": "sha-" + COMMIT_NEW,
        "digest": "sha256:" + "4" * 64,
    }
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(payload).encode()})
    assert channel.resolve(verify_images=False).manifest.version == "v1.2.3"


def test_update_selection_refuses_downgrade_and_allows_newer_or_same(tmp_path):
    payload = _manifest_payload(version="v1.2.3")
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(payload).encode()})
    with pytest.raises(ReleaseDowngradeError, match="v1.4.0"):
        channel.resolve(current_version="v1.4.0", verify_images=False)
    assert channel.resolve(current_version="v1.2.3", verify_images=False).manifest.version == "v1.2.3"
    assert channel.resolve(current_version="v1.0.0", verify_images=False).manifest.version == "v1.2.3"
    assert version_key("v1.0.0-rc.1") < version_key("v1.0.0") < version_key("v1.0.1") < version_key("v2.0.0")


def test_resolve_by_commit_checks_latest_then_lists_releases(tmp_path):
    old = _manifest_payload(version="v1.2.2", commit=COMMIT_OLD)
    new = _manifest_payload(version="v1.2.3", commit=COMMIT_NEW)
    releases = [
        {"tag_name": "v1.2.3", "draft": False, "assets": [{"name": "official-release.json", "browser_download_url": "https://example.com/v1.2.3.json"}]},
        {"tag_name": "v1.2.2", "draft": False, "assets": [{"name": "official-release.json", "browser_download_url": "https://example.com/v1.2.2.json"}]},
    ]
    channel = _channel(tmp_path, {
        "https://example.com/latest.json": json.dumps(new).encode(),
        "https://example.com/releases.json": json.dumps(releases).encode(),
        "https://example.com/v1.2.3.json": json.dumps(new).encode(),
        "https://example.com/v1.2.2.json": json.dumps(old).encode(),
    })
    verified = channel.resolve(commit=COMMIT_OLD, verify_images=False)
    assert verified.manifest.version == "v1.2.2" and verified.manifest.commit == COMMIT_OLD
    with pytest.raises(ReleaseValidationError, match="No Official Release publishes"):
        channel.resolve(commit="c" * 40, verify_images=False)


def test_list_releases_sorted_and_offline_falls_back_to_verified_cache(tmp_path):
    old = _manifest_payload(version="v1.2.2", commit=COMMIT_OLD)
    new = _manifest_payload(version="v1.2.3", commit=COMMIT_NEW)
    releases = [
        {"tag_name": "v1.2.2", "draft": False, "assets": [{"name": "official-release.json", "browser_download_url": "https://example.com/v1.2.2.json"}]},
        {"tag_name": "v1.2.3", "draft": False, "assets": [{"name": "official-release.json", "browser_download_url": "https://example.com/v1.2.3.json"}]},
        {"tag_name": "v1.2.4", "draft": True, "assets": []},
    ]
    payloads = {
        "https://example.com/releases.json": json.dumps(releases).encode(),
        "https://example.com/v1.2.3.json": json.dumps(new).encode(),
        "https://example.com/v1.2.2.json": json.dumps(old).encode(),
    }
    channel = _channel(tmp_path, payloads)
    summaries = channel.list_releases()
    assert [item.version for item in summaries] == ["v1.2.3", "v1.2.2"]
    offline = _channel(tmp_path, {})
    assert [item.version for item in offline.list_releases()] == ["v1.2.3", "v1.2.2"]
    assert offline.resolve(verify_images=False).manifest.version == "v1.2.3"
    with pytest.raises(ReleaseUnavailable):
        _channel(tmp_path / "empty", {}).resolve(verify_images=False)


def test_source_archive_checksum_cache_and_safe_extraction(tmp_path):
    data, sha = _source_archive()
    payload = _manifest_payload(source_sha=sha)
    channel = _channel(tmp_path, {
        "https://example.com/latest.json": json.dumps(payload).encode(),
        "https://example.com/source.tar.gz": data,
    })
    verified = channel.resolve(verify_images=True)
    destination = tmp_path / "source"
    channel.fetch_source(verified, destination)
    assert (destination / "README.md").read_bytes() == b"factory\n"
    assert (destination / "sandbox/script.sh").stat().st_mode & 0o111
    # Second fetch reuses the checksummed cached archive without the network.
    requested = len(channel.requested)
    channel.fetch_source(verified, tmp_path / "source2")
    assert len(channel.requested) == requested

    tampered = _channel(tmp_path / "tampered", {
        "https://example.com/latest.json": json.dumps(payload).encode(),
        "https://example.com/source.tar.gz": b"not the archive",
    })
    with pytest.raises(ReleaseIntegrityError, match="checksum"):
        tampered.fetch_source(tampered.resolve(verify_images=True), tmp_path / "out")

    malicious = io.BytesIO()
    with tarfile.open(fileobj=malicious, mode="w:gz") as archive:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 4
        archive.addfile(info, io.BytesIO(b"evil"))
    with pytest.raises(ReleaseValidationError, match="unsafe path"):
        extract_archive(malicious.getvalue(), tmp_path / "bad")


def test_source_extraction_accepts_zip_without_links(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("software-factory-1/file.txt", "ok")
    extract_archive(buffer.getvalue(), tmp_path / "zip")
    assert (tmp_path / "zip/file.txt").read_text() == "ok"
    link_buffer = io.BytesIO()
    with tarfile.open(fileobj=link_buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("software-factory/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        archive.addfile(info)
    with pytest.raises(ReleaseValidationError, match="link"):
        extract_archive(link_buffer.getvalue(), tmp_path / "link")


def test_applied_release_state_records_only_successful_updates(tmp_path):
    channel = _channel(tmp_path, {"https://example.com/latest.json": json.dumps(_manifest_payload()).encode()})
    assert channel.applied_version() is None
    release = channel.resolve(verify_images=False)
    channel.record_applied(release)
    assert channel.applied_version() == "v1.2.3"
    assert channel.applied_release()["commit"] == COMMIT_NEW
    assert channel.resolve(verify_images=False).manifest.version == "v1.2.3"


def test_deployment_mode_is_explicit_and_release_plan_vars_are_digest_pinned():
    assert deployment_channel({}) == "source"
    assert deployment_channel({"FACTORY_DEPLOYMENT_CHANNEL": "official-release"}) == "official-release"
    assert deployment_channel({"FACTORY_DEPLOYMENT_CHANNEL": "consumer"}) == "official-release"
    assert official_release_mode({"FACTORY_RELEASE_CHANNEL": "official"})
    assert not official_release_mode({"FACTORY_DEPLOYMENT_CHANNEL": "source"})
    assert official_mode_env({"FACTORY_RELEASE_MANIFEST_URL": "https://mirror.example/release.json"}) == {
        "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
        "FACTORY_RELEASE_MANIFEST_URL": "https://mirror.example/release.json",
    }
    manifest = OfficialReleaseManifest.model_validate(_manifest_payload())
    plan = release_plan_for(manifest)
    assert plan["official_release"] is True
    assert plan["release_version"] == "v1.2.3"
    assert plan["commit"] == COMMIT_NEW
    assert plan["groups"]["deployment-backend"] == release_markers(manifest)["DEPLOYMENT_BACKEND_FINGERPRINT"]
    for stack, expected in (("core-factory", CORE_FACTORY_IMAGES), ("core-deployment", CORE_DEPLOYMENT_IMAGES)):
        vars_map = release_image_vars_for(release_type(manifest), stack=stack)
        expected_env = {IMAGE_ENV_VARS[component] for component in expected if component in IMAGE_ENV_VARS}
        actual_env = {name for name in vars_map if name.endswith("_IMAGE")}
        assert actual_env == expected_env
        assert all("@sha256:" in value for key, value in vars_map.items() if key.endswith("_IMAGE"))


class release_type:
    def __init__(self, manifest):
        self.manifest = manifest
        self.image_vars = {}
        self.markers = {}
        self.fingerprint = "f" * 64

def test_publisher_builds_an_anonymous_digest_pinned_manifest_for_all_images(tmp_path):
    from types import SimpleNamespace

    from sandbox.release_channel._publish import build_manifest

    source = tmp_path / "software-factory-v1.0.0.tar.gz"
    source.write_bytes(b"checksummed source archive")
    calls = []

    class Client:
        def get(self, url, **kwargs):
            calls.append(("GET", url, kwargs))
            return SimpleNamespace(status_code=200, json=lambda: {"token": "anonymous-token"})

        def head(self, url, **kwargs):
            calls.append(("HEAD", url, kwargs))
            headers = {
                "docker-content-digest": "sha256:" + "a" * 64,
                "Docker-Content-Digest": "sha256:" + "a" * 64,
            }
            return SimpleNamespace(status_code=200, headers=headers)

    root = Path(__file__).resolve().parents[2]
    manifest = build_manifest(
        owner="YoungMahesh",
        repo="software-factory",
        version="1.0.0",
        commit=COMMIT_NEW,
        source_url="https://github.com/YoungMahesh/software-factory/releases/download/v1.0.0/software-factory-v1.0.0.tar.gz",
        source_file=source,
        root=root,
        dockerhub_owner="youngmahesh",
        http_client=Client(),
    )

    assert manifest["version"] == "v1.0.0" and manifest["release_tag"] == "v1.0.0"
    assert manifest["channel"] == "official" and manifest["schema_version"] == 1
    assert manifest["commit"] == COMMIT_NEW
    assert manifest["source"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert set(manifest["images"]) == {*IMAGE_ENV_VARS, "environment-default", "environment-modal"}
    assert all(image["digest"] == "sha256:" + "a" * 64 for image in manifest["images"].values())
    for component in ("environment-default", "environment-modal"):
        assert manifest["images"][component]["repository"] == "docker.io/youngmahesh/software-factory-environment"
    assert manifest["images"]["factory-backend"]["repository"] == "ghcr.io/youngmahesh/software-factory-factory-backend"
    heads = [call for call in calls if call[0] == "HEAD"]
    assert len(heads) == 7
    assert all(call[2]["headers"]["Authorization"] == "Bearer anonymous-token" for call in heads)
    assert all("Authorization" not in call[2].get("headers", {}) for call in calls if call[0] == "GET")



def test_release_validation_requires_ghcr_stack_images_and_docker_hub_environment_images(tmp_path):
    stack_on_hub = _manifest_payload()
    stack_on_hub["images"]["factory-backend"]["repository"] = "docker.io/youngmahesh/software-factory-factory-backend"
    channel = _channel(tmp_path / "a", {"https://example.com/latest.json": json.dumps(stack_on_hub).encode()})
    with pytest.raises(ReleaseValidationError, match="official GHCR repository convention"):
        channel.resolve(verify_images=False)

    env_on_ghcr = _manifest_payload()
    env_on_ghcr["images"]["environment-default"]["repository"] = "ghcr.io/youngmahesh/software-factory-environment"
    channel = _channel(tmp_path / "b", {"https://example.com/latest.json": json.dumps(env_on_ghcr).encode()})
    with pytest.raises(ReleaseValidationError, match="official environment repository"):
        channel.resolve(verify_images=False)
