"""Tunnel and age keys plus Resource Plane access: validated locally, imported once, write-only."""

import socket

import pytest

from connection_support import (
    ADMIN_TOKEN, AGE_KEY, EVERY_SECRET, OTHER_ADMIN_TOKEN, OTHER_AGE_KEY, OTHER_TUNNEL_TOKEN, TUNNEL_TOKEN, age_key, tunnel_token,
)
from host_config_support import reopen
from sandbox.host_config import REGISTRY, Rejected
from sandbox.host_config import _connection_validators as shape

SECRET_KEYS = ("tunnel_token", "age_private_key", "staging_age_private_key", "resource_plane_admin_token")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """None of these Connections is checked over the network, on save or on import."""
    def refuse(*args, **kwargs):
        raise AssertionError("a network connection was attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)


# -- shape checks ------------------------------------------------------------------------------------------------
def test_the_bech32_checksum_matches_the_published_test_vector():
    assert shape._bech32_valid("2uel5l", "a") is True  # BIP-173: "A12UEL5L"
    assert shape._bech32_valid("2uel5m", "a") is False


def test_an_age_secret_key_is_accepted_and_a_typo_or_wrong_shape_is_refused():
    assert shape.age_private_key(f"  {AGE_KEY}\n") == AGE_KEY
    typo = AGE_KEY[:-1] + ("Q" if AGE_KEY[-1] != "Q" else "P")
    for bad in (typo, AGE_KEY[:-1], AGE_KEY.lower(), "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p", "AGE-SECRET-KEY-1", f"{AGE_KEY}\n{AGE_KEY}", ""):
        with pytest.raises(Rejected) as failure:
            shape.age_private_key(bad)
        assert AGE_KEY not in str(failure.value) and (len(bad) <= 16 or bad not in str(failure.value))


def test_a_tunnel_token_is_base64_json_with_account_tunnel_and_secret():
    assert shape.tunnel_token(f" {TUNNEL_TOKEN} ") == TUNNEL_TOKEN
    assert shape.tunnel_token(TUNNEL_TOKEN.rstrip("=")) == TUNNEL_TOKEN.rstrip("=")
    import base64
    import json
    missing_secret = base64.b64encode(json.dumps({"a": "x", "t": "y"}).encode()).decode()
    not_json = base64.b64encode(b"just text").decode()
    for bad in ("", "not base64 at all", "a b", missing_secret, not_json, base64.b64encode(b"[]").decode()):
        with pytest.raises(Rejected) as failure:
            shape.tunnel_token(bad)
        assert not bad or bad not in str(failure.value)


def test_an_admin_token_is_one_string_with_no_whitespace():
    assert shape.admin_token(f" {ADMIN_TOKEN} ") == ADMIN_TOKEN
    for bad in ("", "two words", "x" * 513):
        with pytest.raises(Rejected):
            shape.admin_token(bad)


def test_every_age_private_key_declares_a_public_derivation():
    age_keys = [key for key in REGISTRY.keys if key.type == "age-private-key"]
    assert {key.name for key in age_keys} == {"age_private_key", "staging_age_private_key"}
    assert all(key.public_value is not None for key in age_keys)


def test_a_saved_age_key_view_exposes_only_its_derived_public_key(config):
    from pyrage.x25519 import Identity

    for name, value in (("age_private_key", AGE_KEY), ("staging_age_private_key", OTHER_AGE_KEY)):
        view = config.save(name, value)
        assert view["public_key"] == str(Identity.from_str(value).to_public())
        assert value not in repr(view)
        assert value not in repr(config.view_all())
        assert config.remove(name) is True
        assert "public_key" not in config.view(name)


def test_no_new_connection_has_a_verify_hook_so_nothing_is_checked_over_the_network():
    for name in (*SECRET_KEYS, "resource_plane_domain"):
        assert REGISTRY.get(name).verify is None


# -- saving, viewing, removing -----------------------------------------------------------------------------------
@pytest.mark.parametrize("name, value, hint", [
    ("tunnel_token", TUNNEL_TOKEN, f"…{TUNNEL_TOKEN[-4:]}"),
    ("age_private_key", AGE_KEY, f"…{AGE_KEY[-4:]}"),
    ("staging_age_private_key", OTHER_AGE_KEY, f"…{OTHER_AGE_KEY[-4:]}"),
    ("resource_plane_admin_token", ADMIN_TOKEN, "…1234" if ADMIN_TOKEN.endswith("1234") else f"…{ADMIN_TOKEN[-4:]}"),
])
def test_a_saved_credential_is_write_only_and_survives_a_restart(config, name, value, hint):
    view = config.save(name, value)
    assert view["hint"] == hint and "value" not in view and view["secret"] is True and view["exportable"] is False
    assert view["source"] == "saved" and reopen(config).resolve(name) == value
    for text in (repr(view), repr(config.view_all()), repr(config.store._db_get_singleton)):
        assert value not in text
    assert config.remove(name) is True and reopen(config).resolve(name) is None


def test_a_refused_value_changes_nothing_and_the_message_never_carries_it(config):
    config.save("age_private_key", AGE_KEY)
    with pytest.raises(Rejected) as failure:
        config.save("age_private_key", "AGE-SECRET-KEY-1-not-a-key")
    assert "not-a-key" not in str(failure.value)
    assert reopen(config).resolve("age_private_key") == AGE_KEY


def test_the_domain_override_is_a_plain_exportable_setting(config):
    assert config.view("resource_plane_domain")["configured"] is False
    view = config.save("resource_plane_domain", "rp.example.com")
    assert view["value"] == "rp.example.com" and view["secret"] is False and view["exportable"] is True
    with pytest.raises(Rejected):
        config.save("resource_plane_domain", "not a domain")


# -- import once -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("variable, name, value", [
    ("CLOUDFLARE_TUNNEL_TOKEN", "tunnel_token", TUNNEL_TOKEN),
    ("AGE_PRIVATE_KEY", "age_private_key", AGE_KEY),
    ("SOPS_AGE_KEY", "age_private_key", AGE_KEY),
    ("RESOURCE_PLANE_ADMIN_TOKEN", "resource_plane_admin_token", ADMIN_TOKEN),
    ("RESOURCE_PLANE_DOMAIN", "resource_plane_domain", "rp.example.com"),
])
def test_the_environment_is_imported_once_offline_and_then_the_store_is_authoritative(config, monkeypatch, variable, name, value):
    monkeypatch.setenv(variable, value)
    assert config.resolve(name) == value and config.view(name)["source"] == "imported"
    monkeypatch.delenv(variable)
    assert reopen(config).resolve(name) == value  # a restart without the variable keeps it
    config.remove(name)
    monkeypatch.setenv(variable, value)
    assert reopen(config).resolve(name) is None  # a removal is not undone by the environment


def test_a_saved_value_beats_a_different_environment_value(config, monkeypatch):
    monkeypatch.setenv("AGE_PRIVATE_KEY", AGE_KEY)
    config.save("age_private_key", OTHER_AGE_KEY)
    assert reopen(config).resolve("age_private_key") == OTHER_AGE_KEY


def test_the_staging_key_never_seeds_from_the_default_age_key_environment(config, monkeypatch):
    monkeypatch.setenv("AGE_PRIVATE_KEY", AGE_KEY)
    monkeypatch.setenv("SOPS_AGE_KEY", AGE_KEY)

    assert config.resolve("staging_age_private_key") is None


def test_an_invalid_environment_value_is_ignored_and_only_its_variable_is_named(config, monkeypatch, caplog):
    monkeypatch.setenv("AGE_PRIVATE_KEY", "AGE-SECRET-KEY-1SECRETLOOKING")
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_TOKEN", "bm90LWpzb24=")
    assert config.resolve("age_private_key") is None and config.resolve("tunnel_token") is None
    assert "AGE_PRIVATE_KEY" in caplog.text and "CLOUDFLARE_TUNNEL_TOKEN" in caplog.text
    assert "SECRETLOOKING" not in caplog.text and "bm90LWpzb24" not in caplog.text


def test_a_domain_equal_to_the_derived_one_is_not_imported_as_an_override(config, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", "https://Resources.Apps.Example.com/")
    assert config.resolve("resource_plane_domain") is None and config.view("resource_plane_domain")["configured"] is False
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", "other.example.com")
    assert config.resolve("resource_plane_domain") is None  # decided once: nothing was stored, nothing is retried


def test_a_domain_that_differs_from_the_derived_one_is_imported_as_an_override(config, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", "rp.elsewhere.example.com")
    assert config.resolve("resource_plane_domain") == "rp.elsewhere.example.com"


def test_nothing_new_is_ever_exportable_unless_it_is_the_plain_domain_setting():
    exportable = {key.name for key in REGISTRY.keys if key.exportable}
    assert "resource_plane_domain" in exportable
    assert not exportable & set(SECRET_KEYS)


def test_helpers_build_distinct_values():
    assert len(set(EVERY_SECRET)) == len(EVERY_SECRET)
    assert age_key(5) != age_key(6) and tunnel_token("YQ==") != tunnel_token("Yg==")
    assert OTHER_TUNNEL_TOKEN != TUNNEL_TOKEN and OTHER_ADMIN_TOKEN != ADMIN_TOKEN
