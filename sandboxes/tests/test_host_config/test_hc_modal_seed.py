"""MODAL_TOKENS is imported once, the store wins afterwards, and cached Modal clients never outlive a change."""

import json
import os
from unittest.mock import MagicMock

import pytest

from modal_profile_support import EVERY_SECRET, ID, OTHER_ID, OTHER_SECRET, SECRET, THIRD_ID, THIRD_SECRET
from sandbox import profiles as profile_config
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.host_config import ModalProfiles


def tokens(*items):
    return json.dumps([
        {"name": name, "token_id": token_id, "token_secret": token_secret, "environment": environment, **({"active": True} if active else {})}
        for name, token_id, token_secret, environment, active in items
    ])


def seeded(tmp_path, verifier, probe, raw):
    return ModalProfiles(FactoryStateStore(tmp_path), verifier=verifier, probe=probe, environ={"MODAL_TOKENS": raw})


def test_a_fresh_install_starts_empty(profiles):
    assert profiles.overview() == {"profiles": [], "default": None}


def test_modal_tokens_is_imported_once_without_asking_modal(tmp_path, modal_env, verifier, probe):
    raw = tokens(("alpha", ID, SECRET, "dev", False), ("beta", OTHER_ID, OTHER_SECRET, "main", True))
    imported = seeded(tmp_path, verifier, probe, raw)
    view = imported.overview()
    assert [(p["name"], p["default"], p["source"], p["environment"]) for p in view["profiles"]] == [
        ("alpha", False, "imported", "dev"), ("beta", True, "imported", "main"),
    ]
    assert verifier.calls == []


def test_without_an_active_flag_the_first_imported_profile_is_the_default(tmp_path, modal_env, verifier, probe):
    imported = seeded(tmp_path, verifier, probe, tokens(("alpha", ID, SECRET, "main", False), ("beta", OTHER_ID, OTHER_SECRET, "main", False)))
    assert imported.overview()["default"] == "alpha"


def test_a_changed_environment_is_ignored_after_the_first_import(tmp_path, modal_env, verifier, probe):
    seeded(tmp_path, verifier, probe, tokens(("alpha", ID, SECRET, "main", True))).overview()
    later = seeded(tmp_path, verifier, probe, tokens(("alpha", THIRD_ID, THIRD_SECRET, "prod", True), ("gamma", OTHER_ID, OTHER_SECRET, "main", False)))
    assert [(e.name, e.token_id) for e in later.entries()] == [("alpha", ID)]


def test_a_saved_token_overrides_the_environment_seed(tmp_path, modal_env, verifier, probe):
    first = seeded(tmp_path, verifier, probe, tokens(("alpha", ID, SECRET, "main", True)))
    first.update_token("alpha", OTHER_ID, OTHER_SECRET)
    again = seeded(tmp_path, verifier, probe, tokens(("alpha", ID, SECRET, "main", True)))
    assert [(e.token_id, e.token_secret, e.imported) for e in again.entries()] == [(OTHER_ID, OTHER_SECRET, False)]


def test_a_removal_is_not_undone_by_a_restart_while_the_variable_is_still_set(tmp_path, modal_env, verifier, probe):
    raw = tokens(("alpha", ID, SECRET, "main", True))
    seeded(tmp_path, verifier, probe, raw).remove("alpha")
    assert seeded(tmp_path, verifier, probe, raw).overview() == {"profiles": [], "default": None}


def test_an_unusable_modal_tokens_value_imports_nothing_and_logs_no_credential(tmp_path, modal_env, verifier, probe, caplog):
    raw = '[{"name": "alpha", "token_id": "' + ID + '", "token_secret": "' + SECRET + '"'
    assert seeded(tmp_path, verifier, probe, raw).overview() == {"profiles": [], "default": None}
    assert not any(secret in caplog.text for secret in EVERY_SECRET)


def test_an_imported_name_that_is_not_valid_here_is_skipped_by_name_only(tmp_path, modal_env, verifier, probe, caplog):
    raw = tokens(("x" * 60, ID, SECRET, "main", False), ("beta", OTHER_ID, OTHER_SECRET, "main", False))
    assert [e.name for e in seeded(tmp_path, verifier, probe, raw).entries()] == ["beta"]
    assert not any(secret in caplog.text for secret in EVERY_SECRET)


# -- process environment and cached clients --------------------------------------------------------------------

def test_the_stored_default_replaces_modal_variables_already_in_the_environment(profiles, monkeypatch):
    monkeypatch.setenv("MODAL_TOKEN_ID", "stale-id")
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "stale-secret")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "stale-env")
    profiles.add("work", ID, SECRET, "dev")
    assert (os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"], os.environ["MODAL_ENVIRONMENT"]) == (ID, SECRET, "dev")
    profiles.add("play", OTHER_ID, OTHER_SECRET, "other")
    assert os.environ["MODAL_TOKEN_ID"] == ID
    profiles.set_default("play")
    assert (os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_ENVIRONMENT"]) == (OTHER_ID, "other")


def test_seeding_leaves_the_environment_alone_when_no_profile_is_stored(tmp_path, modal_env, monkeypatch):
    from sandbox.server import seed_modal_environment_from_tokens
    set_default_store(FactoryStateStore(tmp_path))
    monkeypatch.setenv("MODAL_TOKEN_ID", "from-dotenv-id")
    seed_modal_environment_from_tokens()
    assert os.environ["MODAL_TOKEN_ID"] == "from-dotenv-id"


def test_seeding_imports_modal_tokens_and_the_store_wins_over_the_environment(tmp_path, modal_env, monkeypatch):
    from sandbox.server import seed_modal_environment_from_tokens
    set_default_store(FactoryStateStore(tmp_path))
    monkeypatch.setenv("MODAL_TOKEN_ID", "from-dotenv-id")
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "from-dotenv-secret")
    monkeypatch.setenv("MODAL_TOKENS", tokens(("alpha", ID, SECRET, "dev", True)))
    seed_modal_environment_from_tokens()
    assert (os.environ["MODAL_TOKEN_ID"], os.environ["MODAL_TOKEN_SECRET"], os.environ["MODAL_ENVIRONMENT"]) == (ID, SECRET, "dev")


def test_removing_the_last_profile_drops_only_the_variables_it_supplied(profiles, monkeypatch):
    profiles.add("work", ID, SECRET, "dev")
    monkeypatch.setenv("MODAL_ENVIRONMENT", "operator-choice")
    profiles.remove("work")
    assert "MODAL_TOKEN_ID" not in os.environ and "MODAL_TOKEN_SECRET" not in os.environ
    assert os.environ["MODAL_ENVIRONMENT"] == "operator-choice"


@pytest.fixture
def cached_clients():
    profile_config._CLIENT_CACHE.clear()
    yield profile_config._CLIENT_CACHE
    profile_config._CLIENT_CACHE.clear()


@pytest.mark.parametrize("change", [
    lambda p: p.add("new", THIRD_ID, THIRD_SECRET),
    lambda p: p.update_token("work", THIRD_ID, THIRD_SECRET),
    lambda p: p.set_default("play"),
    lambda p: p.remove("play"),
])
def test_every_change_clears_the_cached_modal_clients(profiles, cached_clients, change):
    profiles.add("work", ID, SECRET)
    profiles.add("play", OTHER_ID, OTHER_SECRET)
    cached_clients["work"] = MagicMock()
    change(profiles)
    assert dict(cached_clients) == {}


def test_a_failed_change_leaves_the_cached_modal_clients_alone(profiles, verifier, cached_clients):
    profiles.add("work", ID, SECRET)
    cached_clients["work"] = client = MagicMock()
    verifier.outcome = RuntimeError("down")
    with pytest.raises(Exception):
        profiles.update_token("work", OTHER_ID, OTHER_SECRET)
    assert cached_clients["work"] is client


def test_a_replaced_token_builds_the_next_client_from_the_new_credentials(profiles, cached_clients, monkeypatch):
    built = []
    monkeypatch.setattr(profile_config.modal.Client, "from_credentials", lambda token_id, token_secret: built.append((token_id, token_secret)) or MagicMock())
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(profiles.store)
    profiles.add("work", ID, SECRET)
    profile_config.get_client_for_profile("work")
    profiles.update_token("work", OTHER_ID, OTHER_SECRET)
    profile_config.get_client_for_profile("work")
    assert built == [(ID, SECRET), (OTHER_ID, OTHER_SECRET)]


# -- profiles.py: host reads the store, the local CLI keeps its sources ---------------------------------------------

@pytest.fixture
def host(profiles, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(profiles.store)
    return profiles


def test_a_host_lists_and_selects_stored_profiles_only(host, monkeypatch, tmp_path):
    host.add("work", ID, SECRET, "dev")
    host.add("play", OTHER_ID, OTHER_SECRET)
    monkeypatch.setenv("MODAL_TOKENS", tokens(("stale", THIRD_ID, THIRD_SECRET, "main", True)))
    monkeypatch.setenv("MODAL_PROFILE", "stale")
    toml = tmp_path / "modal.toml"
    toml.write_text('[toml-profile]\ntoken_id = "t"\ntoken_secret = "s"\n')
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(toml))
    assert set(profile_config.load_profiles_config()) == {"work", "play"}
    assert profile_config.get_active_profile_name() == "work"
    assert profile_config.get_available_profiles() == [
        {"name": "work", "active": True, "environment": "dev"}, {"name": "play", "active": False, "environment": "main"},
    ]
    assert profile_config.get_profile_credentials("play") == {"token_id": OTHER_ID, "token_secret": OTHER_SECRET}
    host.set_default("play")
    assert profile_config.get_active_profile_name() == "play"


def test_a_host_with_no_stored_profile_lists_none_even_with_a_modal_toml(host, monkeypatch, tmp_path):
    toml = tmp_path / "modal.toml"
    toml.write_text('[toml-profile]\ntoken_id = "t"\ntoken_secret = "s"\n')
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(toml))
    assert profile_config.load_profiles_config() == {} and profile_config.get_available_profiles() == []


def test_the_local_cli_keeps_modal_tokens_and_the_modal_toml(profiles, monkeypatch, tmp_path):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    set_default_store(profiles.store)
    profiles.add("stored", ID, SECRET)
    monkeypatch.setenv("MODAL_TOKENS", tokens(("env-profile", OTHER_ID, OTHER_SECRET, "main", True)))
    assert set(profile_config.load_profiles_config()) == {"env-profile"}
    assert profile_config.get_active_profile_name() == "env-profile"
    monkeypatch.delenv("MODAL_TOKENS")
    toml = tmp_path / "modal.toml"
    toml.write_text('[toml-profile]\ntoken_id = "t"\ntoken_secret = "s"\nactive = true\n')
    assert set(profile_config.load_profiles_config(toml)) == {"toml-profile"}


# -- launches ---------------------------------------------------------------------------------------------------

def test_a_host_launch_hands_the_stored_profiles_to_the_sandbox_as_modal_tokens(host):
    from sandbox.host_config import apply_to_secrets
    host.add("work", ID, SECRET, "dev")
    host.add("play", OTHER_ID, OTHER_SECRET)
    host.set_default("play")
    secrets = {"MODAL_TOKENS": "stale-from-dotenv"}
    apply_to_secrets(secrets, modal_requested=True)
    assert json.loads(secrets["MODAL_TOKENS"]) == [
        {"name": "work", "token_id": ID, "token_secret": SECRET, "environment": "dev"},
        {"name": "play", "token_id": OTHER_ID, "token_secret": OTHER_SECRET, "environment": "main", "active": True},
    ]
    # The sandbox reads it back with the same parser the local CLI uses.
    parsed = profile_config.parse_modal_tokens_data(secrets["MODAL_TOKENS"])
    assert set(parsed) == {"work", "play"} and parsed["play"]["active"] is True


def test_a_host_launch_with_no_stored_profile_drops_a_stale_modal_tokens(host):
    from sandbox.host_config import apply_to_secrets
    secrets = {"MODAL_TOKENS": "stale-from-dotenv"}
    apply_to_secrets(secrets)
    assert "MODAL_TOKENS" not in secrets


def test_a_host_launch_without_the_modal_request_hands_no_stored_profile(host):
    """ADR 0208 decision 4: Modal Profiles reach only a launch that requests --modal."""
    from sandbox.host_config import apply_to_secrets
    host.add("work", ID, SECRET, "dev")
    secrets = {"MODAL_TOKENS": "stale-from-dotenv"}
    apply_to_secrets(secrets)
    assert "MODAL_TOKENS" not in secrets


def test_modal_tooling_on_a_host_needs_a_stored_profile_not_the_environment(host, monkeypatch):
    from sandbox.host_config import modal_tokens
    host.overview()  # the first read decided the import: nothing was set then
    monkeypatch.setenv("MODAL_TOKENS", tokens(("stale", THIRD_ID, THIRD_SECRET, "main", True)))
    assert modal_tokens() is None
    host.add("work", ID, SECRET)
    assert modal_tokens() is not None
