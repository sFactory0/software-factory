"""Authenticated preview and reviewed launch through the Factory Backend and real claims."""

import base64
import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from profile_pool_support import ABSENT, OWNER
from sandbox._launcher_secrets import LaunchSecrets
from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.launcher import SandboxLauncher
from sandbox.profile_pool import sandbox_claims, ProfilePreviewChanged, SandboxProfilesPreview
from sandbox.profile_pool._launch import LocalTransport
from sandbox.web import create_app


@pytest.fixture
def environment(codex_pool, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(codex_pool.store)
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, store=codex_pool.store, backend=codex_pool.backend)
    set_default_store(None)


def authenticate(environment):
    environment.client.headers["Authorization"] = "Basic " + base64.b64encode(b"operator:password").decode()


def preview(environment, **params):
    response = environment.client.get("/api/sandboxes/launch-profiles", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_preview_is_authenticated_scoped_and_does_not_claim_profiles(environment):
    assert environment.client.get("/api/sandboxes/launch-profiles").status_code == 401
    authenticate(environment)
    one = preview(environment, profile="one")
    two = preview(environment, profile="two")
    assert one != two
    assert one["codex"]["label"] == two["claude"]["label"] == "A"
    assert all(OWNER not in volume.files for volume in environment.backend.volumes.values())
    assert environment.client.get("/api/sandboxes/launch-profiles?profile=all").status_code == 400
    assert environment.client.get("/api/sandboxes/launch-profiles?profile=missing").status_code == 400


def test_provider_preview_is_authenticated_and_reports_manual_fallbacks(environment):
    assert environment.client.get("/api/sandboxes/launch-providers").status_code == 401
    authenticate(environment)
    response = environment.client.get("/api/sandboxes/launch-providers")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    providers = response.json()["providers"]
    assert set(providers) == {"antigravity", "opencode", "codex", "claude"}
    assert providers["antigravity"]["attachment"] in {"host-accounts", "manual"}
    assert providers["opencode"]["attachment"] in {"host-key", "manual"}
    assert providers["codex"] == {"attachment": "manual"}
    assert providers["claude"] == {"attachment": "manual"}


def test_preview_outage_is_actionable_and_does_not_leak_details(environment, monkeypatch):
    authenticate(environment)
    monkeypatch.setattr(environment.backend, "open_volume", MagicMock(side_effect=OSError("secret detail")))
    response = environment.client.get("/api/sandboxes/launch-profiles")
    assert response.status_code == 503
    assert "Refresh profiles" in response.json()["detail"]
    assert "secret detail" not in response.text


@pytest.mark.parametrize("path", ["/api/sandboxes", "/api/sandboxes/stream"])
def test_review_and_modal_scope_reach_the_launch_request(environment, monkeypatch, path):
    authenticate(environment)
    reviewed = preview(environment, profile="two")
    launch = MagicMock(return_value=(MagicMock(), LaunchResponse(sandbox_id="sb", app_name="app", sandbox_name="box")))
    monkeypatch.setattr("sandbox.launcher.launch_sandbox", launch)
    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda profile: profile)
    response = environment.client.post(path, json={"mode": "standalone", "name": "app", "profile": "two",
                                                    "testing": True, "profile_preview": reviewed, "t3_connect": False})
    assert response.status_code == 200
    request = launch.call_args.args[0]
    assert request.profile == "two" and request.testing
    assert request.profile_preview.model_dump() == reviewed


@pytest.mark.parametrize("path", ["/api/sandboxes", "/api/sandboxes/stream"])
def test_changed_review_is_a_conflict_on_both_launch_routes(environment, monkeypatch, path):
    authenticate(environment)
    reviewed = preview(environment)
    monkeypatch.setattr("sandbox.launcher.launch_sandbox", MagicMock(side_effect=ProfilePreviewChanged("Profiles changed. Review again.")))
    response = environment.client.post(path, json={"mode": "standalone", "name": "app", "profile_preview": reviewed})
    if path.endswith("stream"):
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events[-1] == {"type": "error", "detail": "Profiles changed. Review again."}
    else:
        assert response.status_code == 409


def test_changed_second_provider_releases_first_claim_before_creating_any_sandbox(environment, tmp_path, monkeypatch):
    authenticate(environment)
    reviewed = preview(environment)
    environment.store.profile_pool("claude").claim_for_sandbox({}, name="other", app="app")
    environment.backend.default_liveness = ABSENT
    environment.backend.sandboxes["other"] = "running"
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    create = MagicMock()
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: MagicMock(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    launcher = SandboxLauncher(
        repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "key", resolve_provenance_fn=lambda _: {},
        sandbox_claims_fn=lambda *args, **kwargs: sandbox_claims(*args, backend=environment.backend,
            transport_for=lambda adapter, config: LocalTransport(environment.store.profile_pool(adapter.name)), **kwargs),
    )
    with pytest.raises(ProfilePreviewChanged, match="Claude profiles changed"):
        launcher.launch(LaunchRequest(name="app", profile_preview=SandboxProfilesPreview(**reviewed)))
    create.assert_not_called()
    assert OWNER not in environment.backend.volumes[("one", "dev", "profiles-a")].files
    assert OWNER not in environment.backend.volumes[("one", "dev", "claude-profiles-c")].files


def test_unconfigured_provider_becoming_configured_requires_review(environment, monkeypatch):
    # Off a Factory Host a pool exists only when the environment names a prefix; on a host it is on by default.
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
    authenticate(environment)
    monkeypatch.delenv("CLAUDE_PROFILE_VOLUME_PREFIX")
    reviewed = preview(environment)
    assert not reviewed["claude"]["configured"]
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    environment.backend.default_liveness = ABSENT
    with pytest.raises(ProfilePreviewChanged):
        with sandbox_claims(dict(os.environ), LaunchRequest(t3=True, profile_preview=reviewed), "one", {}, {},
                            {"instance_name": "new", "app_name": "app"}, lambda _: None, backend=environment.backend,
                            transport_for=lambda adapter, config: LocalTransport(environment.store.profile_pool(adapter.name))):
            pytest.fail("Changed configuration was accepted")
    assert OWNER not in environment.backend.volumes[("one", "dev", "profiles-a")].files


def test_t3_disabled_does_not_validate_or_claim_a_preview(environment):
    authenticate(environment)
    reviewed = preview(environment)
    environment.store.profile_pool("codex").claim_for_sandbox({}, name="other", app="app")
    with sandbox_claims({}, LaunchRequest(profile_preview=reviewed), "one", {}, {}, {}, lambda _: None,
                        enabled=False, backend=environment.backend) as claims:
        assert claims.label("codex") is None
