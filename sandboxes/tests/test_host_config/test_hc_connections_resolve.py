"""Launch, Central Config Store, and Resource Plane readers use the store on a Factory Host and the environment elsewhere."""

import json

import pytest
from pyrage.x25519 import Identity

from connection_support import ADMIN_TOKEN, AGE_KEY, OTHER_ADMIN_TOKEN, OTHER_AGE_KEY, OTHER_TUNNEL_TOKEN, TUNNEL_TOKEN
from sandbox import db_host_client, env_store, host_config
from sandbox._launcher_secrets import build_sandbox_secrets
from sandbox.apps import LaunchCoordinator
from sandbox.apps._store import set_default_store

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def host(config, modal_env, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    set_default_store(config.store)
    yield config
    set_default_store(None)


def test_on_a_host_the_saved_key_wins_and_a_stale_environment_key_is_not_a_fallback(host, monkeypatch):
    host.save("age_private_key", AGE_KEY)
    monkeypatch.setenv("AGE_PRIVATE_KEY", OTHER_AGE_KEY)
    monkeypatch.setenv("SOPS_AGE_KEY", OTHER_AGE_KEY)
    assert env_store.resolve_age_key() == AGE_KEY
    assert env_store.resolve_age_key(f" {OTHER_AGE_KEY} ") == OTHER_AGE_KEY  # an explicit argument still wins
    host.remove("age_private_key")
    assert env_store.resolve_age_key() is None


def test_off_the_host_the_environment_is_read_in_the_old_order(config, monkeypatch):
    assert env_store.resolve_age_key() is None
    monkeypatch.setenv("SOPS_AGE_KEY", OTHER_AGE_KEY)
    assert env_store.resolve_age_key() == OTHER_AGE_KEY
    monkeypatch.setenv("AGE_PRIVATE_KEY", AGE_KEY)
    assert env_store.resolve_age_key() == AGE_KEY


def test_a_host_imports_the_environment_key_once_then_follows_the_store(host, monkeypatch):
    monkeypatch.setenv("AGE_PRIVATE_KEY", AGE_KEY)
    assert env_store.resolve_age_key() == AGE_KEY
    host.remove("age_private_key")
    assert env_store.resolve_age_key() is None


def test_decryption_on_a_host_ignores_an_inherited_environment_key(host, monkeypatch):
    monkeypatch.setenv("SOPS_AGE_KEY", OTHER_AGE_KEY)
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "A=1\n", ""

    def run(cmd, **kwargs):
        seen["env"] = kwargs["env"]
        return Done()

    monkeypatch.setattr(env_store.shutil, "which", lambda name: "/usr/bin/sops")
    monkeypatch.setattr(env_store.subprocess, "run", run)
    assert env_store.decrypt_sops_payload("cipher") == "A=1\n"
    assert "SOPS_AGE_KEY" not in seen["env"]
    env_store.decrypt_sops_payload("cipher", age_private_key=AGE_KEY)
    assert seen["env"]["SOPS_AGE_KEY"] == AGE_KEY


def test_resource_plane_access_on_a_host_comes_from_the_store_then_the_derived_domain(host, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", OTHER_ADMIN_TOKEN)
    host.save("resource_plane_admin_token", ADMIN_TOKEN)
    assert host.resolve("resource_plane_domain") is None  # decided once: nothing to import
    monkeypatch.setenv("DB_HOST_DOMAIN", "stale.example.com")
    config = db_host_client.resolve_db_host_config()
    assert config.admin_token == ADMIN_TOKEN and config.domain == "resources.apps.example.com"
    host.save("resource_plane_domain", "rp.example.com")
    assert db_host_client.resolve_db_host_config().domain == "rp.example.com"
    assert db_host_client.resolve_db_host_config(domain="x.example.com", token="explicit").admin_token == "explicit"
    host.remove("resource_plane_admin_token")
    with pytest.raises(ValueError, match="Factory Settings > Connections"):
        db_host_client.resolve_db_host_config()


def test_resource_plane_access_off_the_host_keeps_reading_the_environment(config, monkeypatch):
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", "rp.example.com")
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", ADMIN_TOKEN)
    resolved = db_host_client.resolve_db_host_config()
    assert (resolved.domain, resolved.admin_token) == ("rp.example.com", ADMIN_TOKEN)
    assert host_config.resource_plane_token(lambda: "from-env") == "from-env"
    assert host_config.resource_plane_domain(lambda: None) is None


def test_the_coordinator_environment_carries_the_saved_connections_and_drops_stale_copies(host, monkeypatch):
    monkeypatch.setenv("AGE_PRIVATE_KEY", OTHER_AGE_KEY)
    monkeypatch.setenv("SOPS_AGE_KEY", OTHER_AGE_KEY)
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", OTHER_ADMIN_TOKEN)
    monkeypatch.setenv("DB_HOST_ADMIN_TOKEN", OTHER_ADMIN_TOKEN)
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_TOKEN", OTHER_TUNNEL_TOKEN)
    host.save("age_private_key", AGE_KEY)
    host.save("resource_plane_admin_token", ADMIN_TOKEN)
    host.remove("tunnel_token")
    env = LaunchCoordinator(store=host.store)._effective_env()
    assert env["AGE_PRIVATE_KEY"] == AGE_KEY and env["RESOURCE_PLANE_ADMIN_TOKEN"] == ADMIN_TOKEN
    assert "SOPS_AGE_KEY" not in env and "DB_HOST_ADMIN_TOKEN" not in env and "CLOUDFLARE_TUNNEL_TOKEN" not in env


def test_launch_secrets_use_the_store_and_derive_the_domain_only_when_a_token_is_saved(host, tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"CLOUDFLARE_TUNNEL_TOKEN={OTHER_TUNNEL_TOKEN}\nSOPS_AGE_KEY={OTHER_AGE_KEY}\nDB_HOST_DOMAIN=stale.example.com\nKEPT=yes\n")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    nothing = build_sandbox_secrets(dotenv, host_config=True).env
    # A store without these Connections removes their .env copies and any dead alias.
    assert "KEPT" not in nothing and not set(nothing) & {"CLOUDFLARE_TUNNEL_TOKEN", "SOPS_AGE_KEY", "AGE_PRIVATE_KEY", "DB_HOST_DOMAIN", "RESOURCE_PLANE_DOMAIN"}
    host.save("tunnel_token", TUNNEL_TOKEN)
    host.save("age_private_key", AGE_KEY)
    host.save("resource_plane_admin_token", ADMIN_TOKEN)
    data = build_sandbox_secrets(dotenv, host_config=True, target_repository_name="example-org/software-factory", factory_repository="example-org/software-factory").env
    assert data["CLOUDFLARE_TUNNEL_TOKEN"] == TUNNEL_TOKEN and data["AGE_PRIVATE_KEY"] == AGE_KEY
    assert data["RESOURCE_PLANE_ADMIN_TOKEN"] == ADMIN_TOKEN and data["RESOURCE_PLANE_DOMAIN"] == "resources.apps.example.com"
    sources = json.loads(data["FACTORY_CREDENTIAL_SOURCES"])
    assert sources["RESOURCE_PLANE_ADMIN_TOKEN"] == "dashboard"
    assert sources["AGE_PRIVATE_KEY"] == "dashboard"
    assert ADMIN_TOKEN not in data["FACTORY_CREDENTIAL_SOURCES"]
    host.save("resource_plane_domain", "rp.example.com")
    assert build_sandbox_secrets(dotenv, host_config=True, target_repository_name="example-org/software-factory", factory_repository="example-org/software-factory").env["RESOURCE_PLANE_DOMAIN"] == "rp.example.com"
    assert "SOPS_AGE_KEY" not in data and "DB_HOST_DOMAIN" not in data


def test_a_local_cli_launch_does_not_touch_the_store(config, tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"AGE_PRIVATE_KEY={AGE_KEY}\nSOPS_AGE_KEY={AGE_KEY}\n")
    config.save("age_private_key", OTHER_AGE_KEY)
    # A project sandbox gets the recipient of the key the run holds, never the private key (ADR 0208 decision 1).
    assert build_sandbox_secrets(dotenv).env == {"AGE_RECIPIENT": str(Identity.from_str(AGE_KEY).to_public())}
