"""Import once, then the store is authoritative: offline, never restored after removal, never overridden."""

import pytest

from host_config_support import reopen, ED25519, OTHER_ED25519, SECRET
from sandbox.host_config import Rejected

pytestmark = pytest.mark.slow_sandbox


def test_the_first_read_imports_a_non_empty_environment_value_without_any_network_call(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_GIT_NAME", "  Ada Lovelace\n")
    assert config.resolve("git_name") == "Ada Lovelace"  # the suite-wide unmocked-HTTP guard would trip on a call
    view = config.view("git_name")
    assert view["source"] == "imported" and view["value"] == "Ada Lovelace" and view["configured"] is True


def test_an_empty_or_missing_environment_value_imports_nothing(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_GIT_EMAIL", "   ")
    assert config.resolve("git_email") is None and config.resolve("timezone") is None
    assert config.view("git_email")["configured"] is False


def test_the_import_happens_once_and_the_store_beats_a_changed_environment(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Berlin")
    assert config.resolve("timezone") == "Europe/Berlin"
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Asia/Tokyo")
    assert reopen(config).resolve("timezone") == "Europe/Berlin"


def test_a_saved_value_beats_the_environment_even_before_the_first_read(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Berlin")
    config.save("timezone", "America/New_York")
    assert reopen(config).resolve("timezone") == "America/New_York"
    assert config.view("timezone")["source"] == "saved"


def test_a_removed_value_is_not_restored_by_a_later_read_or_restart(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_GIT_NAME", "Ada")
    assert config.resolve("git_name") == "Ada"
    assert config.remove("git_name") is True
    for later in (config, reopen(config), reopen(config)):
        assert later.resolve("git_name") is None and later.view("git_name")["configured"] is False


def test_removal_before_any_read_still_blocks_the_import(config, monkeypatch):
    monkeypatch.setenv("DEFAULT_GIT_NAME", "Ada")
    assert config.remove("git_name") is False  # nothing was stored, but the decision is recorded
    assert reopen(config).resolve("git_name") is None


def test_an_invalid_environment_value_is_not_imported_and_is_not_retried(config, monkeypatch, caplog):
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Mars/Olympus")
    assert config.resolve("timezone") is None
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Berlin")
    assert reopen(config).resolve("timezone") is None
    assert "Mars/Olympus" not in caplog.text and "DEFAULT_TIMEZONE" in caplog.text


def test_the_first_non_empty_seed_variable_wins_and_the_legacy_alias_is_honoured(config, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_DOMAIN", "legacy.example.com")
    assert config.resolve("tunnel_domain") == "legacy.example.com"
    monkeypatch.setenv("MODAL_SANDBOX_TUNNEL_DOMAIN", "primary.example.com")
    assert reopen(config).resolve("tunnel_domain") == "legacy.example.com"  # already decided


def test_a_credential_is_imported_once_from_the_environment_as_well(config, monkeypatch):
    monkeypatch.setenv("TEST_TOKEN", SECRET)
    assert config.resolve("test_token") == SECRET
    assert config.view("test_token")["source"] == "imported"
    monkeypatch.setenv("TEST_TOKEN", "stale-value-in-env")
    assert reopen(config).resolve("test_token") == SECRET
    config.remove("test_token")
    assert reopen(config).resolve("test_token") is None


def test_ssh_environment_variable_has_no_effect_and_the_tracked_key_is_the_fallback(config, monkeypatch):
    from shared.image import load_ssh_pub_key
    monkeypatch.setenv("SSH_AUTHORIZED_KEY", OTHER_ED25519)
    assert config.resolve("ssh_public_key") == load_ssh_pub_key()
    assert config.view("ssh_public_key")["source"] == "default"
    config.save("ssh_public_key", ED25519)
    assert reopen(config).resolve("ssh_public_key") == ED25519
    config.remove("ssh_public_key")
    assert reopen(config).resolve("ssh_public_key") == load_ssh_pub_key()  # removal returns to the fallback


def test_an_unknown_key_is_an_error(config):
    with pytest.raises(KeyError):
        config.resolve("nope")
    with pytest.raises(Rejected):
        config.save("timezone", "Mars/Olympus")
    assert config.resolve("timezone") is None  # a refused save changes nothing
