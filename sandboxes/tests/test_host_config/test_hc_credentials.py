"""Credentials are write-only: hints only, verified before storing, and never present in responses or logs."""

import json
import logging

import pytest

from host_config_support import reopen, OTHER_SECRET, SECRET, Rejected, Unavailable

pytestmark = pytest.mark.slow_sandbox


def test_a_saved_credential_is_viewed_as_a_hint_and_never_as_a_value(config):
    saved = config.save("test_token", f"  {SECRET}\n")
    assert saved["hint"] == "…abcd" and saved["secret"] is True and saved["exportable"] is False
    assert saved["source"] == "saved" and "value" not in saved
    everything = json.dumps([saved, config.view("test_token"), config.view_all()])
    assert SECRET not in everything and SECRET[:-4] not in everything
    assert config.resolve("test_token") == SECRET  # the resolver is the only reader


def test_view_all_separates_settings_from_credentials(config):
    names = {part: [item["key"] for item in items] for part, items in config.view_all().items()}
    assert names["credentials"] == ["github_app_private_key", "exa_api_key", "context7_api_key", "tunnel_token", "age_private_key", "staging_age_private_key", "resource_plane_admin_token", "factory_test_user_password", "test_token"]
    assert names["settings"] == ["git_name", "git_email", "timezone", "tunnel_domain", "codex_pool_prefix", "claude_pool_prefix", "ssh_public_key",
        "modal_gvisor_cpu_limit", "modal_gvisor_memory_limit_gib", "modal_vm_cpu_limit", "modal_vm_memory_limit_gib",
        "openshell_cpu_limit", "openshell_memory_limit_gib", "docker_cloud_size",
        "github_app_id", "github_app_installation_id", "resource_plane_domain",
        "factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name"]


def test_a_credential_lives_in_its_own_record_and_a_setting_never_does(config):
    from sandbox.host_config import _state
    config.save("test_token", SECRET)
    config.save("git_name", "Ada")
    with config.store._tx(read_only=True) as conn:
        settings = config.store._db_get_singleton(conn, _state.SETTINGS_RECORD, _state.Record)
        credentials = config.store._db_get_singleton(conn, _state.CREDENTIALS_RECORD, _state.Record)
    assert set(settings.entries) == {"git_name"} and set(credentials.entries) == {"test_token"}
    assert SECRET not in settings.model_dump_json()


def test_the_value_is_checked_before_it_is_stored_and_a_failure_keeps_the_old_one(config, verify):
    config.save("test_token", SECRET)
    verify.outcome = Rejected("The service rejected the token.")
    with pytest.raises(Rejected, match="rejected the token"):
        config.save("test_token", OTHER_SECRET)
    verify.outcome = Unavailable("The service is unreachable.")
    with pytest.raises(Unavailable):
        config.save("test_token", OTHER_SECRET)
    assert verify.calls == [SECRET, OTHER_SECRET, OTHER_SECRET]
    assert reopen(config).resolve("test_token") == SECRET and config.view("test_token")["hint"] == "…abcd"


def test_a_hook_message_that_carries_the_value_is_replaced(config, verify):
    verify.outcome = Rejected(f"bad token {OTHER_SECRET}")
    with pytest.raises(Rejected) as failure:
        config.save("test_token", OTHER_SECRET)
    assert OTHER_SECRET not in str(failure.value)


def test_nothing_secret_is_logged_through_save_failure_import_and_removal(config, verify, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("TEST_TOKEN", SECRET)
    config.resolve("test_token")
    verify.outcome = Rejected("The service rejected the token.")
    with pytest.raises(Rejected):
        config.save("test_token", OTHER_SECRET)
    verify.outcome = None
    config.save("test_token", OTHER_SECRET)
    config.remove("test_token")
    assert SECRET not in caplog.text and OTHER_SECRET not in caplog.text


def test_a_credential_value_is_not_in_the_repr_of_its_stored_entry(config):
    from sandbox.host_config import _state
    config.save("test_token", SECRET)
    entry = _state.read(config.store, config.registry.get("test_token"))
    assert SECRET not in repr(entry) and SECRET not in str(entry)


def test_the_database_files_are_private_to_the_owner(config):
    config.save("test_token", SECRET)
    for suffix in ("", "-wal", "-shm"):
        path = config.store.db_path.with_name(config.store.db_path.name + suffix)
        if path.exists():
            assert path.stat().st_mode & 0o077 == 0
