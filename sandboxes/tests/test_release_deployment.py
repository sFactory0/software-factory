"""Official Release Channel integration in consumer deployments (no GitHub credential)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.deployment_stack._host import HostExecutor
from sandbox.release_channel import OfficialReleaseManifest, VerifiedRelease, release_markers
from sandbox.release_channel._plan import release_image_vars

COMMIT = "d" * 40


def _manifest():
    images = {}
    for component in (
        "factory-backend", "automation-worker", "automation-runtime", "t3-host", "testing-runner",
        "dashboard-web", "deployer-web", "deployment-backend-api", "deployment-backend-worker",
        "resources-web",
    ):
        repo = "ghcr.io/youngmahesh/software-factory-" + ("resources-web" if component == "resources-web" else component)
        images[component] = {"repository": repo, "tag": f"sha-{COMMIT}", "digest": "sha256:" + "9" * 64}
    for component in ("environment-default", "environment-modal"):
        images[component] = {
            "repository": "docker.io/youngmahesh/software-factory-environment",
            "tag": "env-" + component, "digest": "sha256:" + "8" * 64,
        }
    return OfficialReleaseManifest.model_validate({
        "schema_version": 1, "channel": "official", "version": "v3.0.0", "release_tag": "v3.0.0",
        "commit": COMMIT, "published_at": "2026-12-16T00:00:00Z",
        "source": {"url": "https://example.com/source.tar.gz", "sha256": "7" * 64},
        "images": images,
    })


class FakeChannel:
    def __init__(self):
        self.manifest = _manifest()
        self.fetched: list[tuple[str, Path]] = []
        self.recorded = None

    def record_applied(self, release):
        self.recorded = release

    def applied_version(self):
        return None

    def resolve(self, *, commit=None, version=None, current_version=None, verify_images=True, allow_cached=True):
        return _release()

    def fetch_source(self, release, destination: Path):
        self.fetched.append((release.manifest.version, destination))
        (destination / "deployment-backend").mkdir(parents=True)
        (destination / "deployment-backend" / "compose.yml").write_text("services: {}\n")
        (destination / "deployment-backend" / "deployment-stack.sh").write_text("#!/bin/sh\n")
        (destination / "dashboard-deployer").mkdir(parents=True)
        (destination / "dashboard-deployer" / "docker-compose.prod.yml").write_text("services: {}\n")
        (destination / "dashboard").mkdir(parents=True)
        (destination / "dashboard" / "docker-compose.prod.yml").write_text("services: {}\n")
        return destination


def _release():
    manifest = _manifest()
    return VerifiedRelease(
        manifest=manifest, manifest_url="https://example.com/release.json",
        fingerprint="f" * 64, image_vars=release_image_vars(manifest), markers=release_markers(manifest),
    )


def test_deployment_stack_host_official_mode_downloads_release_verifies_digests_and_skips_github_login(tmp_path, monkeypatch):
    import subprocess

    from sandbox.release_channel import release_channel

    channel = FakeChannel()
    monkeypatch.setenv("FACTORY_DEPLOYMENT_CHANNEL", "official-release")
    monkeypatch.setattr("sandbox.release_channel.release_channel", lambda values=None: channel)
    monkeypatch.setattr("sandbox.release_channel.resolve_release_for_deployment", lambda *a, **kw: _release())
    monkeypatch.setattr(
        "sandbox.config.resolve_web_ui_credentials",
        lambda **_kw: {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "secret"},
    )
    monkeypatch.setattr("sandbox.deployment_stack._host.resolve_apps_base_domain", lambda *a, **kw: "apps.example.com")
    values = {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "secret", "APPS_BASE_DOMAIN": "apps.example.com"}
    executor = HostExecutor(values=values)
    staged = {}
    executor._write_file = lambda path, content, mode="0600": staged.__setitem__(path, content)
    executor._config = lambda: None
    ssh_calls: list[str] = []

    def fake_ssh(script, *, input_bytes=None, timeout=180):
        ssh_calls.append(script)
        if "cat " in script and ".status" in script:
            return subprocess.CompletedProcess([], 0, "STATUS=ready\nLABEL=Host live\nHOST_VERIFIED=true\nERROR=\n", "")
        return subprocess.CompletedProcess([], 0, "", "")

    executor._ssh = fake_ssh
    login_runs = []
    monkeypatch.setattr(
        "sandbox.deployment_stack._host.build_ssh_cmd", lambda _cfg, script: ["ssh", script]
    )
    monkeypatch.setattr(
        "sandbox.deployment_stack._host.subprocess.run",
        lambda argv, **kwargs: (login_runs.append(argv), subprocess.CompletedProcess([], 0, b"", b""))[1],
    )
    handle = executor.start("run-official", COMMIT)
    assert handle.release_version == "v3.0.0"
    assert channel.fetched and channel.fetched[0][0] == "v3.0.0"
    backend_env = staged["/opt/deployment-backend/incoming/.env"].decode()
    assert "FACTORY_DEPLOYMENT_CHANNEL=official-release" in backend_env
    assert "GH_ORG_NAME" not in backend_env
    assert "sha256:" + "9" * 64 in backend_env
    deployer_env = staged["/opt/dashboard-deployer/incoming/.env"].decode()
    assert "DEPLOYER_WEB_IMAGE=ghcr.io/youngmahesh/software-factory-deployer-web@sha256:" in deployer_env
    assert not login_runs  # no docker login and no GitHub credential in official mode
    assert any("setsid -f ./deployment-stack.sh run-official " + COMMIT in call for call in ssh_calls)


def test_release_runtime_plan_and_images_are_digest_pinned_and_recorded():
    from sandbox.deployments import _release_runtime

    release = _release()

    class Runtime:
        def __init__(self):
            self.values = {"FACTORY_DEPLOYMENT_CHANNEL": "official-release"}
            self.log = lambda line: None
            self._image_vars = {}
            self._plans = {}
            self._resolutions = {}
            self._component_commits = {}
            self._release_cache = {}

    runtime = Runtime()
    import sandbox.deployments._release_runtime as rel
    rel.release_channel = lambda values=None: FakeChannel()
    plan = rel.plan_artifacts(runtime, COMMIT, Path("/tmp/ignore"))
    assert plan["release_version"] == "v3.0.0"
    assert plan["commit"] == COMMIT
    assert plan["groups"]["deployment-backend"] == release_markers(release.manifest)["DEPLOYMENT_BACKEND_FINGERPRINT"]
    image_vars = _release_runtime.ensure_images(runtime, COMMIT, Path("/tmp/ignore"), plan)
    assert image_vars["FACTORY_BACKEND_IMAGE"].endswith("@sha256:" + "9" * 64)
    assert image_vars["DASHBOARD_WEB_IMAGE"].endswith("@sha256:" + "9" * 64)
    assert image_vars["FACTORY_BACKEND_FINGERPRINT"] == release_markers(release.manifest)["FACTORY_BACKEND_FINGERPRINT"]
    assert runtime._resolutions[COMMIT]["artifacts"]
