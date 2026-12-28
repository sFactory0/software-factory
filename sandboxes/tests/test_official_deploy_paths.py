"""Official Release Consumer Deployment Mode source paths (no GitHub credential)."""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox.deployments import _source
from sandbox.docs_deploy import execute_docs_publish
from sandbox.release_channel import OfficialReleaseManifest, VerifiedRelease, release_markers
from sandbox.release_channel._plan import release_image_vars

pytestmark = pytest.mark.slow_sandbox

COMMIT = "9" * 40


def _manifest() -> OfficialReleaseManifest:
    images = {}
    for component in ("factory-backend", "t3-host", "resources-web"):
        images[component] = {
            "repository": f"ghcr.io/youngmahesh/software-factory-{component}",
            "tag": f"sha-{COMMIT}", "digest": "sha256:" + "7" * 64,
        }
    for component in ("environment-default", "environment-modal"):
        images[component] = {
            "repository": "docker.io/youngmahesh/software-factory-environment",
            "tag": f"env-{component}", "digest": "sha256:" + "6" * 64,
        }
    return OfficialReleaseManifest.model_validate({
        "schema_version": 1, "channel": "official", "version": "v4.0.0", "release_tag": "v4.0.0",
        "commit": COMMIT, "published_at": "2026-12-16T00:00:00Z",
        "source": {"url": "https://example.com/source.tar.gz", "sha256": "5" * 64},
        "images": images,
    })


def _verified() -> VerifiedRelease:
    manifest = _manifest()
    return VerifiedRelease(
        manifest=manifest, manifest_url="https://example.com/official-release.json",
        fingerprint="f" * 64, image_vars=release_image_vars(manifest),
        markers=release_markers(manifest), source_cached=True,
    )


class FakeChannel:
    def __init__(self):
        self.resolved = []
        self.fetched = []

    def resolve(self, *, commit=None, version=None, current_version=None, verify_images=False, allow_cached=True):
        self.resolved.append((commit, version, verify_images))
        return _verified()

    def fetch_source(self, release, destination: Path):
        self.fetched.append(destination)
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "mkdocs.yml").write_text("site_name: Test\n", encoding="utf-8")
        return destination


@pytest.fixture
def channel(monkeypatch):
    fake = FakeChannel()
    monkeypatch.setattr("sandbox.release_channel.release_channel", lambda values=None: fake)
    monkeypatch.setattr(
        "sandbox.release_channel.resolve_release_for_deployment",
        lambda *args, **kwargs: _verified(),
    )
    return fake


def test_official_source_resolve_and_checkout_use_release_without_github_credentials(tmp_path, channel):
    values = {"FACTORY_DEPLOYMENT_CHANNEL": "official-release"}
    assert _source.resolve_main(values) == COMMIT
    destination = tmp_path / "source"
    assert _source.checkout(destination, COMMIT, values) == destination
    assert channel.fetched == [destination]
    assert (destination / "mkdocs.yml").is_file()


def test_docs_publish_from_an_official_release_source_needs_no_github_token(tmp_path, channel, monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GH_ORG_NAME", raising=False)
    seen: dict = {}

    def build(repo_dir, *, commit, commit_short, log_cb=None):
        seen["build"] = (commit, repo_dir / "mkdocs.yml")
        site = repo_dir / "site"
        site.mkdir()
        return site

    def publish(site_dir, **kwargs):
        seen["publish"] = kwargs
        return {"id": "dpl_official", "url": "dpl.vercel.app", "state": "READY"}

    result = execute_docs_publish(
        COMMIT, factory_root=tmp_path,
        env={
            "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
            "FACTORY_DOCS_VERCEL_PROJECT_ID": "prj_docs",
            "APPS_BASE_DOMAIN": "apps.example.com",
        },
        build_fn=build, publish_fn=publish, verify_fn=lambda *_: None, credentials=object(),
    )

    assert result["deployment_id"] == "dpl_official"
    assert seen["build"][0] == COMMIT
    assert seen["publish"]["project_id"] == "prj_docs"
    assert channel.fetched
