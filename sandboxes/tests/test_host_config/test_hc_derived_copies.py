"""Characterization of the Host Configuration readers that repeat registry keys (ADR 0148, decision 2).

These pin what the connection overlay does today, so deriving its variable and key tables from ``REGISTRY``
cannot change a launch environment.
"""

import pytest

from connection_support import ADMIN_TOKEN, AGE_KEY, OTHER_AGE_KEY, TUNNEL_TOKEN
from sandbox.apps._store import set_default_store
from sandbox.host_config import overlay_connections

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
