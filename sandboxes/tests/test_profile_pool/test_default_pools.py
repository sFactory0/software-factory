"""On a Factory Host the Sign-in Pools are on by default and use the stored status secret (ADR 0130, decisions 7 and 9)."""

import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest
from sandbox.host_config import HostConfig
from sandbox.profile_pool import sandbox_claims
from sandbox.profile_pool._launch import LocalTransport
from sandbox.web import create_app


@pytest.fixture
def host(codex_pool, monkeypatch):
    for variable in ("CODEX_PROFILE_VOLUME_PREFIX", "CLAUDE_PROFILE_VOLUME_PREFIX", "CODEX_STATUS_SECRET", "CLAUDE_STATUS_SECRET"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    set_default_store(codex_pool.store)
    yield codex_pool
    set_default_store(None)


def test_a_pool_with_no_environment_prefix_is_configured_under_the_default_prefix(host):
    assert host.pool.configured
    assert host.pool.status({})["volume_prefix"] == "factory-codex"
    assert {key[2] for key in host.volumes} == {"factory-codex-a", "factory-codex-b", "factory-codex-c"}


def test_a_saved_prefix_names_the_volumes(host):
    HostConfig().save("codex_pool_prefix", "renamed")
    assert host.pool.status({})["volume_prefix"] == "renamed"
    assert host.pool.claim_for_sandbox({}, name="ghost", app="repo", expected_prefix="renamed")["prefix"] == "renamed"


def test_a_launch_signs_its_status_token_with_the_stored_secret(host):
    secret = HostConfig().resolve("codex_status_secret")
    env = {}
    config = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.com"}  # no status secret anywhere in the environment
    with sandbox_claims(config, LaunchRequest(t3=True, profile="one"), "one", env, {}, {"instance_name": "new", "app_name": "app"}, lambda _: None,
                        backend=host.backend, transport_for=lambda adapter, cfg: LocalTransport(host.store.profile_pool(adapter.name))):
        pass
    from sandbox import codex_profiles
    assert codex_profiles.decode_status_access(env["CODEX_STATUS_TOKEN"], secret) == "one"
    assert secret not in repr(env)


def test_the_status_endpoint_verifies_tokens_with_the_stored_secret(host, monkeypatch):
    from sandbox import codex_profiles
    adapter = codex_profiles.ADAPTER
    token = adapter.status_access("https://factory.example.com", HostConfig().resolve("codex_status_secret"), "one", 60)["CODEX_STATUS_TOKEN"]
    monkeypatch.setattr(codex_profiles, "list_profiles", lambda prefix, client=None, **kw: [])
    monkeypatch.setattr("sandbox.web.get_client_for_profile", lambda profile: None)
    with TestClient(create_app()) as client:
        ok = client.get("/api/codex/profiles", headers={"Authorization": f"Bearer {token}"})
        assert ok.status_code == 200
        forged = adapter.status_access("https://factory.example.com", "another-secret", "one", 60)["CODEX_STATUS_TOKEN"]
        assert client.get("/api/codex/profiles", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_the_pool_view_says_whether_this_is_a_local_factory(host, monkeypatch):
    monkeypatch.delenv("FACTORY_LOCAL_FACTORY", raising=False)
    assert host.pool.status({})["local_factory"] is False
    monkeypatch.setenv("FACTORY_LOCAL_FACTORY", "1")
    assert host.pool.status({})["local_factory"] is True
