"""Characterization of the Host Configuration readers that repeat registry keys (ADR 0148, decision 2).

These pin what the connection overlay, the Sign-in Pool readers and the status secrets do today, so deriving their
variable and key tables from ``REGISTRY`` cannot change a launch environment or a pool prefix.
"""

import pytest

from connection_support import ADMIN_TOKEN, AGE_KEY, OTHER_AGE_KEY, TUNNEL_TOKEN
from sandbox.apps._store import set_default_store
from sandbox.host_config import overlay_connections, pool_prefix, status_secret
from sandbox.host_config._pool_prefix import DEFAULT_PREFIXES

# The launch variables the connection overlay owns, and the stale aliases the host drops with them.
OVERLAID = ("CLOUDFLARE_TUNNEL_TOKEN", "AGE_PRIVATE_KEY", "STAGING_AGE_PRIVATE_KEY", "RESOURCE_PLANE_ADMIN_TOKEN", "RESOURCE_PLANE_DOMAIN")
ALIASES = ("CF_TOKEN", "SOPS_AGE_KEY", "DB_HOST_ADMIN_TOKEN", "RESOURCE_PLANE_TOKEN", "DB_HOST_TOKEN", "DB_HOST_DOMAIN",
           "RESOURCE_PLANE_URL", "DB_HOST_URL")
STORED = {
    "tunnel_token": TUNNEL_TOKEN,
    "age_private_key": AGE_KEY,
    "staging_age_private_key": OTHER_AGE_KEY,
    "resource_plane_admin_token": ADMIN_TOKEN,
    "resource_plane_domain": "rp.example.com",
}


@pytest.fixture
def host(monkeypatch, config):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(config.store)
    yield config
    set_default_store(None)


@pytest.fixture
def off_host(monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)


def _everything_in_the_environment() -> dict[str, str]:
    env = {name: f"env-{name.lower()}" for name in OVERLAID}
    env.update({alias: f"alias-{alias.lower()}" for alias in ALIASES})
    env["UNRELATED"] = "kept"
    return env


def test_on_a_host_stored_connections_are_set_and_stale_copies_are_dropped(host):
    for key, value in STORED.items():
        host.save(key, value)
    env = overlay_connections(_everything_in_the_environment())
    assert env == {
        "CLOUDFLARE_TUNNEL_TOKEN": TUNNEL_TOKEN,
        "AGE_PRIVATE_KEY": AGE_KEY,
        "STAGING_AGE_PRIVATE_KEY": OTHER_AGE_KEY,
        "RESOURCE_PLANE_ADMIN_TOKEN": ADMIN_TOKEN,
        "RESOURCE_PLANE_DOMAIN": "rp.example.com",
        "UNRELATED": "kept",
    }


def test_on_a_host_an_absent_connection_removes_its_variable_even_when_the_environment_has_one(host):
    # Nothing stored: the environment copies are imported (offline, once) only when set, so a removal sticks.
    env = overlay_connections({"CLOUDFLARE_TUNNEL_TOKEN": "env-token", "UNRELATED": "kept"})
    assert "CLOUDFLARE_TUNNEL_TOKEN" not in env
    assert env == {"UNRELATED": "kept"}


def test_on_a_host_every_overlaid_variable_and_alias_is_dropped_when_nothing_is_stored(host):
    env = overlay_connections(_everything_in_the_environment())
    assert env == {"UNRELATED": "kept"}


def test_off_a_host_the_environment_is_returned_untouched(off_host):
    original = _everything_in_the_environment()
    env = overlay_connections(original)
    assert env is original
    assert env == _everything_in_the_environment()


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_on_a_host_the_pool_prefix_defaults_then_follows_the_store(host, provider):
    assert pool_prefix(provider) == DEFAULT_PREFIXES[provider]
    assert pool_prefix(provider, fallback={}) == DEFAULT_PREFIXES[provider]


@pytest.mark.parametrize("provider,variable", [("codex", "CODEX_PROFILE_VOLUME_PREFIX"), ("claude", "CLAUDE_PROFILE_VOLUME_PREFIX")])
def test_on_a_host_the_pool_prefix_imports_its_environment_variable_once(host, monkeypatch, provider, variable):
    monkeypatch.setenv(variable, " imported.pool ")
    assert pool_prefix(provider) == "imported.pool"
    monkeypatch.setenv(variable, "later.pool")
    assert pool_prefix(provider) == "imported.pool"


@pytest.mark.parametrize("provider,variable", [("codex", "CODEX_PROFILE_VOLUME_PREFIX"), ("claude", "CLAUDE_PROFILE_VOLUME_PREFIX")])
def test_off_a_host_the_pool_prefix_reads_only_its_own_variable(off_host, monkeypatch, provider, variable):
    other = "claude" if provider == "codex" else "codex"
    monkeypatch.setenv(variable, "  pool-here  ")
    assert pool_prefix(provider) == "pool-here"
    assert pool_prefix(provider, fallback={variable: "from-fallback"}) == "from-fallback"
    assert pool_prefix(provider, fallback={f"{other.upper()}_PROFILE_VOLUME_PREFIX": "other"}) == ""


def test_off_a_host_the_pool_is_off_without_a_variable(off_host, monkeypatch):
    monkeypatch.delenv("CODEX_PROFILE_VOLUME_PREFIX", raising=False)
    assert pool_prefix("codex", fallback={}) == ""


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_on_a_host_a_status_secret_is_generated_once_and_stable(host, provider):
    first = status_secret(provider)
    assert first and len(first) >= 32
    assert status_secret(provider) == first


def test_on_a_host_the_two_providers_status_secrets_differ(host):
    assert status_secret("codex") != status_secret("claude")


@pytest.mark.parametrize("provider,variable", [("codex", "CODEX_STATUS_SECRET"), ("claude", "CLAUDE_STATUS_SECRET")])
def test_on_a_host_a_status_secret_imports_its_environment_variable_once(host, monkeypatch, provider, variable):
    monkeypatch.setenv(variable, "imported-secret")
    assert status_secret(provider) == "imported-secret"
    monkeypatch.setenv(variable, "later-secret")
    assert status_secret(provider) == "imported-secret"


@pytest.mark.parametrize("provider,variable", [("codex", "CODEX_STATUS_SECRET"), ("claude", "CLAUDE_STATUS_SECRET")])
def test_off_a_host_the_status_secret_reads_only_its_own_variable(off_host, monkeypatch, provider, variable):
    other = "CLAUDE_STATUS_SECRET" if provider == "codex" else "CODEX_STATUS_SECRET"
    monkeypatch.setenv(variable, "  off-host-secret  ")
    assert status_secret(provider) == "off-host-secret"
    assert status_secret(provider, fallback={variable: "fallback-secret"}) == "fallback-secret"
    assert status_secret(provider, fallback={other: "wrong-provider"}) == ""
