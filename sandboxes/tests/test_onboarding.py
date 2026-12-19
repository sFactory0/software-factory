"""Official Release onboarding: pre-dashboard page, draft safety, and bootstrap orchestration."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tarfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sandbox.onboarding import (
    BootstrapDraft,
    INSTALL_STEPS,
    OnboardingService,
    build_install_env,
    create_onboarding_app,
    redacted,
    run_install,
)
from sandbox.release_channel._models import OfficialReleaseManifest, VerifiedRelease

COMMIT = "c" * 40


def _manifest() -> OfficialReleaseManifest:
    images = {}
    for component in (
        "factory-backend", "automation-worker", "automation-runtime", "t3-host", "testing-runner",
        "dashboard-web", "deployer-web", "deployment-backend-api", "deployment-backend-worker",
        "resources-web",
    ):
        repo = "ghcr.io/youngmahesh/software-factory-" + ("resources-web" if component == "resources-web" else component)
        images[component] = {"repository": repo, "tag": "sha-" + COMMIT, "digest": "sha256:" + "3" * 64}
    for component in ("environment-default", "environment-modal"):
        images[component] = {
            "repository": "docker.io/youngmahesh/software-factory-environment",
            "tag": "env-" + component, "digest": "sha256:" + "4" * 64,
        }
    return OfficialReleaseManifest.model_validate({
        "schema_version": 1, "channel": "official", "version": "v2.0.0", "release_tag": "v2.0.0",
        "commit": COMMIT, "published_at": "2026-12-16T00:00:00Z",
        "source": {"url": "https://example.com/source.tar.gz", "sha256": "5" * 64},
        "images": images,
    })


class FakeChannel:
    manifest_url = "https://example.com/release.json"
    cache_dir = Path("/tmp/sf-test-release-cache")

    def __init__(self):
        self.resolved = []
        self.fetched = []
        self.applied = None
        self.releases = [{"version": "v2.0.0", "commit": COMMIT, "release_tag": "v2.0.0", "published_at": "2026-12-16T00:00:00Z", "manifest_url": self.manifest_url, "image_count": 12}]

    def list_releases(self, limit=20):
        return self.releases[:limit]

    def resolve(self, *, version=None, commit=None, current_version=None, verify_images=True, allow_cached=True):
        self.resolved.append((version, commit, verify_images))
        manifest = _manifest()
        return VerifiedRelease(
            manifest=manifest, manifest_url=self.manifest_url, fingerprint="f" * 64,
            image_vars={}, markers={}, source_cached=False,
        )

    def fetch_source(self, verified, destination: Path) -> Path:
        self.fetched.append((verified.manifest.version, destination))
        (destination / "deployment-backend").mkdir(parents=True)
        (destination / "sandbox").mkdir(parents=True)
        (destination / "sandbox" / "main.py").write_text("# release\n", encoding="utf-8")
        return destination

    def record_applied(self, verified):
        self.applied = verified.manifest.version


def _draft(tmp_path, **patch):
    key = tmp_path / "factory-host-key"
    key.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n-----END OPENSSH PRIVATE KEY-----\n")
    values = {
        "release_version": "v2.0.0",
        "ssh_host": "203.0.113.10",
        "ssh_user": "root",
        "ssh_port": 2222,
        "ssh_key_path": str(key),
        "apps_base_domain": "apps.example.com",
        "dashboard_username": "operator",
        "dashboard_password": "super-secret-dashboard-password",
        "cloudflare_dns_api_token": "cf-secret-token",
    }
    values.update(patch)
    return BootstrapDraft.model_validate(values)


def test_onboarding_page_is_a_real_local_ui_with_no_github_credential_step():
    app = create_onboarding_app(OnboardingService(channel=FakeChannel()))
    response = TestClient(app).get("/")
    assert response.status_code == 200
    html = response.text
    for marker in (
        'id="onboarding-release"', 'id="onboarding-ssh-host"', 'id="onboarding-ssh-key-path"',
        'id="onboarding-apps-base-domain"', 'id="onboarding-dashboard-username"',
        'id="onboarding-dashboard-password"', 'id="onboarding-cloudflare-token"',
        'id="onboarding-install"', 'id="onboarding-steps"', "/api/onboarding/install",
        "No GitHub token, organization, GHCR credential, or GitHub App installation is required.",
    ):
        assert marker in html
    for forbidden in ('id="onboarding-github-token"', "GitHub organization", "GH_TOKEN"):
        assert forbidden not in html


def test_release_listing_and_draft_api_never_echo_secrets_or_accept_github_fields(tmp_path):
    channel = FakeChannel()
    service = OnboardingService(channel=channel)
    client = TestClient(create_onboarding_app(service))
    releases = client.get("/api/onboarding/releases")
    assert releases.status_code == 200
    assert releases.json()["releases"][0]["version"] == "v2.0.0"

    secret = "super-secret-dashboard-password"
    cf = "cf-secret-token"
    response = client.put("/api/onboarding/draft", json={
        "release_version": "v2.0.0",
        "ssh_host": "203.0.113.10",
        "ssh_port": 22,
        "ssh_key_path": str(tmp_path / "key"),
        "apps_base_domain": "apps.example.com",
        "dashboard_username": "operator",
        "dashboard_password": secret,
        "cloudflare_dns_api_token": cf,
    })
    # Key path does not need to exist for saving a draft.
    assert response.status_code == 200
    body = response.json()
    assert secret not in json.dumps(body) and cf not in json.dumps(body)
    assert body["draft"]["dashboard_password_set"] is True
    assert body["draft"]["cloudflare_dns_set"] is True
    state = client.get("/api/onboarding/state").json()
    assert secret not in json.dumps(state) and cf not in json.dumps(state)

    forbidden = client.put("/api/onboarding/draft", json={"github_token": "ghp_not_allowed"})
    assert forbidden.status_code == 422
    assert "GitHub tokens, organizations, and App installations are not part of" in forbidden.json()["detail"]
    assert "ghp_not_allowed" not in forbidden.text
    invalid = client.put("/api/onboarding/draft", json={"ssh_host": "bad host!"})
    assert invalid.status_code == 422
    assert "ssh_host" in invalid.json()["detail"]


def test_install_validation_requires_complete_draft_and_existing_key(tmp_path):
    service = OnboardingService(channel=FakeChannel(), start_thread=lambda fn: fn())
    client = TestClient(create_onboarding_app(service))
    response = client.post("/api/onboarding/install")
    assert response.status_code == 422
    assert "Complete the onboarding form" in response.json()["detail"]
    key = str(tmp_path / "missing-key")
    client.put("/api/onboarding/draft", json=_draft(tmp_path).model_dump(exclude={"dashboard_password"}) | {"ssh_key_path": key, "dashboard_password": "pw"})
    response = client.post("/api/onboarding/install")
    assert response.status_code == 422
    assert "SSH private key file not found" in response.json()["detail"]


def test_install_runs_release_verification_then_existing_host_commands_without_github_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ghp_should_never_be_used")
    monkeypatch.setenv("GH_ORG_NAME", "stale-org")
    monkeypatch.setenv("GHCR_TOKEN", "ghcr-should-never-be-used")
    channel = FakeChannel()
    draft = _draft(tmp_path)
    calls = []

    def runner(argv, *, env, cwd):
        calls.append((argv, env, cwd))

    verified, host_url = run_install(draft, channel=channel, runner=runner)

    assert verified.manifest.version == "v2.0.0"
    assert host_url == "https://apps.example.com"
    assert [call[0] for call in calls] == [
        ["infra", "deployment-backend", "bootstrap", "--commit", COMMIT],
        ["infra", "deploy", "--commit", COMMIT],
        ["infra", "caddy", "--bootstrap", "--wildcard"],
        ["infra", "dashboard", "--commit", COMMIT],
        ["infra", "deployer", "--commit", COMMIT],
    ]
    assert channel.resolved == [("v2.0.0", None, True)]
    assert channel.applied == "v2.0.0"
    for _, env, cwd in calls:
        assert env["FACTORY_DEPLOYMENT_CHANNEL"] == "official-release"
        assert env["FACTORY_RELEASE_MANIFEST_URL"] == channel.manifest_url
        assert env["APPS_BASE_DOMAIN"] == "apps.example.com"
        assert env["WEB_UI_USERNAME"] == "operator"
        assert env["WEB_UI_PASSWORD"] == draft.dashboard_password
        assert env["FACTORY_HOST_SSH_HOST"] == "203.0.113.10"
        assert env["FACTORY_HOST_SSH_PORT"] == "2222"
        assert env["FACTORY_HOST_SSH_KEY"] == str(Path(draft.ssh_key_path).resolve())
        assert env["CLOUDFLARE_DNS_API_TOKEN"] == draft.cloudflare_dns_api_token
        assert "GH_TOKEN" not in env and "GH_ORG_NAME" not in env and "GHCR_TOKEN" not in env
        assert "source" in cwd
        assert env["PYTHONPATH"].startswith(str(Path(cwd) / "sandboxes"))
        assert secret_not_in_env_state(env, draft)


def secret_not_in_env_state(env, draft):
    # The values are deliberately present only in their explicit env vars, never in unrelated metadata keys.
    return all(value not in json.dumps({k: v for k, v in env.items() if k not in {"WEB_UI_PASSWORD", "CLOUDFLARE_DNS_API_TOKEN"}})
               for value in draft.secret_values())


def test_install_failure_redacts_secrets_stops_later_steps_and_does_not_record_release(tmp_path):
    channel = FakeChannel()
    draft = _draft(tmp_path)
    calls = []
    steps = []

    def runner(argv, *, env, cwd):
        calls.append(argv)
        if argv[:2] == ["infra", "deploy"]:
            raise RuntimeError("deploy failed with " + draft.dashboard_password + " and ghp_" + "a" * 20)

    with pytest.raises(RuntimeError) as caught:
        run_install(draft, channel=channel, runner=runner, on_step=lambda step, status, detail=None: steps.append((step, status, detail)))
    assert draft.dashboard_password not in str(caught.value)
    assert "ghp_" not in str(caught.value)
    assert "super-secret" not in json.dumps(steps)
    assert [call[:2] for call in calls] == [["infra", "deployment-backend"], ["infra", "deploy"]]
    assert channel.applied is None


def test_service_install_updates_steps_and_status_and_blocks_concurrent_installs(tmp_path):
    channel = FakeChannel()
    calls = []
    service = OnboardingService(
        channel=channel,
        runner=lambda argv, **_: calls.append(argv),
        start_thread=lambda fn: fn(),
    )
    service.update_draft(_draft(tmp_path).model_dump())
    started = service.start_install()
    state = service.status()
    assert state["state"] == "succeeded"
    assert state["host_url"] == "https://apps.example.com"
    assert state["release_version"] == "v2.0.0" and state["commit"] == COMMIT
    assert [step["id"] for step in state["steps"]] == [step_id for step_id, _ in INSTALL_STEPS]
    assert all(step["status"] == "succeeded" for step in state["steps"])
    assert "super-secret" not in json.dumps(state) and "cf-secret" not in json.dumps(state)
    assert len(calls) == 5
    # A finished install can be reset; the draft secrets are not returned anywhere.
    reset = service.reset()
    assert reset["state"] == "idle"
    assert "dashboard_password" not in json.dumps(reset)


def test_failed_service_install_marks_running_step_failed_and_skips_remaining(tmp_path):
    channel = FakeChannel()

    def runner(argv, *, env, cwd):
        if argv[:2] == ["infra", "dashboard"]:
            raise RuntimeError("dashboard failed with super-secret-dashboard-password")

    service = OnboardingService(channel=channel, runner=runner, start_thread=lambda fn: fn())
    service.update_draft(_draft(tmp_path).model_dump())
    client = TestClient(create_onboarding_app(service))
    response = client.post("/api/onboarding/install")
    assert response.status_code == 202
    state = service.status()
    assert state["state"] == "failed"
    assert "super-secret-dashboard-password" not in json.dumps(state)
    steps = {step["id"]: step for step in state["steps"]}
    assert steps["dashboard"]["status"] == "failed"
    assert steps["deployer"]["status"] == "skipped"
    assert channel.applied is None


def test_latest_official_release_installs_when_release_version_is_omitted(tmp_path):
    channel = FakeChannel()
    service = OnboardingService(
        channel=channel, runner=lambda *args, **kwargs: None, start_thread=lambda fn: fn(),
    )
    draft = _draft(tmp_path).model_dump()
    draft.pop("release_version")
    updated = service.update_draft(draft)
    assert updated["draft"]["release_version"] is None
    assert "release_version" not in service._validated_draft().missing_fields()

    status = service.start_install()

    assert status["state"] == "succeeded"
    assert status["release_version"] == "v2.0.0"
    assert status["commit"] == COMMIT
    assert channel.resolved == [(None, None, True)]
    assert channel.applied == "v2.0.0"


def test_build_install_env_scrubs_github_tokens_and_sets_source_pythonpath(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    draft = _draft(tmp_path)
    env = build_install_env(draft, source_root=Path("/tmp/release-source"), manifest_url="https://example.com/m.json", cache_dir=tmp_path / "cache")
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "GHCR_TOKEN"):
        assert key not in env
    assert env["PYTHONPATH"].startswith("/tmp/release-source/sandboxes:/tmp/release-source")
    assert env["FACTORY_RELEASE_CACHE_DIR"] == str(tmp_path / "cache")


def test_redacted_removes_secret_values_and_github_tokens():
    text = redacted("failed with hunter2 and ghp_" + "a" * 20, ("hunter2",))
    assert "hunter2" not in text and "ghp_" not in text
