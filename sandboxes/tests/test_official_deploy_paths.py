"""Official Release Consumer Deployment Mode paths for Resources, Staging, and Docs jobs."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.deployments import _source
from sandbox.deployment_host._store import DeploymentStore
from sandbox.docs_deploy import execute_docs_deploy
from sandbox.release_channel import OfficialReleaseManifest, VerifiedRelease, release_markers
from sandbox.release_channel._plan import release_image_vars
from sandbox.resources_deploy import execute_resources_deploy
from sandbox.staging_deploy import execute_staging_deploy

COMMIT = "9" * 40
KEY = "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----"


def _manifest() -> OfficialReleaseManifest:
    images = {}
    for component in (
        "factory-backend", "t3-host", "dashboard-web", "deployer-web",
        "deployment-backend-api", "deployment-backend-worker", "resources-web",
    ):
        repo = "ghcr.io/youngmahesh/software-factory-" + (
            "resources-web" if component == "resources-web" else component
        )
        images[component] = {"repository": repo, "tag": f"sha-{COMMIT}", "digest": "sha256:" + "7" * 64}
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
        rp = destination / "resource-plane"
        rp.mkdir(parents=True, exist_ok=True)
        (rp / "deploy.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (rp / "docker-compose.prod.yml").write_text("services: {}\n", encoding="utf-8")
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


def _base_config() -> dict[str, str]:
    return {
        "FACTORY_DEPLOYMENT_CHANNEL": "official-release",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": KEY,
        "APPS_BASE_DOMAIN": "apps.example.com",
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj_factory_dashboard",
    }


def test_resources_job_uses_official_release_without_github_or_ghcr_credentials(tmp_path, channel, monkeypatch):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("resources", commit=COMMIT)
    seen: dict[str, object] = {}

    def remote_deploy(cfg, *, stream=False, timeout=900, env_vars=None):
        seen["env_vars"] = dict(env_vars or {})
        return 0, "resources-web deployed\n"

    def sync(_cfg, source_dir=None):
        seen["rp_files"] = (source_dir / "deploy.sh").is_file()
        return True

    result = execute_resources_deploy(
        job.deploy_id,
        store,
        config_fn=lambda: _base_config() | {"CLOUDFLARE_DNS_API_TOKEN": "cf-token"},
        verify_health_fn=lambda url, commit: seen.update(health=(url, commit)),
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        remote_env_exists_fn=lambda _cfg: True,
        sync_fn=sync,
        remote_deploy_fn=remote_deploy,
        caddy_route_fn=lambda *args, **kwargs: (True, "Caddy route ready"),
        compose_logs_fn=lambda *args, **kwargs: [],
    )

    assert result.status == "ready", result.error
    assert channel.fetched and seen["rp_files"] is True
    assert seen["health"] == ("https://resources.apps.example.com", COMMIT)
    env_vars = seen["env_vars"]
    assert env_vars["NEXT_PUBLIC_RESOURCES_COMMIT"] == COMMIT
    assert env_vars["RESOURCES_WEB_IMAGE"].endswith("@sha256:" + "7" * 64)
    for forbidden in ("GH_TOKEN", "GHCR_TOKEN", "GHCR_USERNAME"):
        assert forbidden not in env_vars


def test_staging_job_runs_in_official_release_mode_without_github_credentials(tmp_path, channel):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("staging", commit=COMMIT)
    seen: dict[str, object] = {}

    def checkout(destination: Path, commit: str, values: dict[str, str]) -> Path:
        destination.mkdir(parents=True)
        seen["checkout"] = (commit, dict(values))
        return destination

    def deploy(cfg, **kwargs):
        seen["deploy"] = kwargs
        return 0

    class Release:
        # The Vercel Preview step is faked: this test pins only the official-release credentials of the backend step.
        def release(self, commit):
            seen["release"] = commit
            return SimpleNamespace(deployment_id="dpl_official", url="factory-dashboard.vercel.app", state="BUILDING")

    result = execute_staging_deploy(
        job.deploy_id,
        store,
        config_fn=_base_config,
        checkout_fn=checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        deploy_fn=deploy,
        revision_fn=lambda domain: COMMIT,
        preview_fn=lambda _values, _domain: Release(),
    )

    assert result.status == "waiting", result.error
    assert seen["release"] == COMMIT
    assert seen["checkout"][0] == COMMIT
    assert seen["deploy"]["dashboard_commit"] == COMMIT
    values = seen["deploy"]["dotenv"]
    assert values["FACTORY_DEPLOYMENT_CHANNEL"] == "official-release"
    assert "GH_TOKEN" not in values and "GH_ORG_NAME" not in values


def test_docs_job_uses_official_release_without_github_credentials(tmp_path, channel, monkeypatch):
    store = DeploymentStore(root_dir=tmp_path)
    store.set_submissions(True)
    store.set_enabled(True)
    job = store.enqueue("docs", commit=COMMIT)
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GH_ORG", "FACTORY_BACKEND_LOCAL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_CHANNEL", "official-release")
    monkeypatch.setenv("FACTORY_DOCS_VERCEL_PROJECT_ID", "prj_docs")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    calls: dict[str, object] = {}

    def clone(destination: Path, *, org_name: str, gh_token: str) -> str:
        calls["clone"] = (org_name, gh_token)
        destination.mkdir(parents=True)
        return COMMIT[:7]

    def build(repo_dir: Path, *, commit: str, commit_short: str, log_cb=None) -> Path:
        calls["build"] = (commit, commit_short)
        site = repo_dir / "site"
        site.mkdir(parents=True)
        return site

    def publish(site_dir: Path, **kwargs) -> None:
        calls["publish"] = kwargs

    result = execute_docs_deploy(
        job.deploy_id,
        store=store,
        clone_fn=clone,
        build_fn=build,
        publish_fn=publish,
    )

    assert result.status == "ready", result.error
    assert result.commit == COMMIT
    assert calls["clone"] == ("", "")
    assert calls["build"][0] == COMMIT
    assert calls["publish"]["commit"] == COMMIT
    assert calls["publish"]["project_id"] == "prj_docs"


def test_official_source_resolve_and_checkout_use_release_without_github_credentials(tmp_path, channel):
    values = {"FACTORY_DEPLOYMENT_CHANNEL": "official-release"}
    assert _source.resolve_main(values) == COMMIT
    destination = tmp_path / "source"
    assert _source.checkout(destination, COMMIT, values) == destination
    assert channel.fetched == [destination]
    assert (destination / "resource-plane" / "deploy.sh").is_file()
    assert (destination / "mkdocs.yml").is_file()
