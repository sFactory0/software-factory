"""Generated status secrets (ADR 0130, decision 7): created once, stable, imported once, and never shown."""

import logging

import pytest
from fastapi.testclient import TestClient

from host_config_support import reopen
from sandbox.apps._store import set_default_store
from sandbox.host_config import pool_prefix, status_secret
from sandbox.web import create_app

NAMES = ("codex_status_secret", "claude_status_secret")


@pytest.fixture
def host(monkeypatch, config):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(config.store)
    yield config
    set_default_store(None)


def test_each_secret_is_generated_on_first_use_and_is_cryptographically_sized(config):
    codex, claude = config.resolve(NAMES[0]), config.resolve(NAMES[1])
    assert codex and claude and codex != claude
    assert len(codex) >= 43  # secrets.token_urlsafe(32)


def test_a_generated_secret_is_created_once_and_stable_across_restarts(config):
    first = config.resolve(NAMES[0])
    assert reopen(config).resolve(NAMES[0]) == first == config.resolve(NAMES[0])
    assert reopen(reopen(config)).resolve(NAMES[1]) == config.resolve(NAMES[1])


def test_an_existing_env_value_is_imported_once_so_deployed_sandboxes_keep_working(config, monkeypatch):
    monkeypatch.setenv("CODEX_STATUS_SECRET", "deployed-secret-value-1234")
    assert config.resolve(NAMES[0]) == "deployed-secret-value-1234"
    monkeypatch.setenv("CODEX_STATUS_SECRET", "a-different-value")
    assert reopen(config).resolve(NAMES[0]) == "deployed-secret-value-1234"
    assert config.view(NAMES[0])["source"] == "imported"


def test_an_unusable_env_value_is_replaced_by_a_generated_one(config, monkeypatch):
    monkeypatch.setenv("CLAUDE_STATUS_SECRET", "two\nlines")
    assert config.resolve(NAMES[1]) not in (None, "", "two\nlines")


def test_the_view_never_carries_a_value_and_the_listing_omits_generated_secrets(config):
    value = config.resolve(NAMES[0])
    assert "value" not in config.view(NAMES[0]) and value not in repr(config.view(NAMES[0]))
    assert [item["key"] for item in config.view_all()["credentials"]] == ["gh_token", "github_app_private_key", "exa_api_key", "context7_api_key", "tunnel_token", "age_private_key", "staging_age_private_key", "resource_plane_admin_token", "test_token"]


@pytest.mark.parametrize("name", NAMES)
def test_nobody_can_enter_or_remove_a_generated_secret(config, name):
    original = config.resolve(name)
    with pytest.raises(KeyError):
        config.save(name, "operator-chosen")
    with pytest.raises(KeyError):
        config.remove(name)
    assert config.resolve(name) == original


def test_routes_do_not_expose_save_remove_or_the_value(host, monkeypatch, caplog):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    secret = host.resolve(NAMES[0])
    with caplog.at_level(logging.DEBUG), TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        listing = client.get("/api/host-config")
        assert secret not in listing.text and "status_secret" not in listing.text
        assert client.put("/api/host-config/codex_status_secret", json={"value": "operator-chosen"}).status_code == 404
        assert client.delete("/api/host-config/codex_status_secret").status_code == 404
    assert secret not in caplog.text


def test_a_host_resolves_the_stored_secret_and_ignores_the_environment_afterwards(host, monkeypatch):
    stored = host.resolve(NAMES[0])
    monkeypatch.setenv("CODEX_STATUS_SECRET", "stale-env-value")
    assert status_secret("codex") == stored


def test_off_a_host_the_environment_is_the_only_source(config, monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    assert status_secret("codex") == "" and pool_prefix("codex") == ""
    monkeypatch.setenv("CODEX_STATUS_SECRET", " cli-secret ")
    assert status_secret("codex") == "cli-secret"
    assert status_secret("claude", {"CLAUDE_STATUS_SECRET": "from-dotenv"}) == "from-dotenv"
