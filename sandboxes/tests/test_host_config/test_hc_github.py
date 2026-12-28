"""The runtime GitHub token is the GitHub Organization Connection, not a saved PAT (ADR 0130, ADR 0202, ADR 0219)."""

import json

import pytest

from sandbox.host_config import REGISTRY, Key, Rejected, HostConfig, _state

pytestmark = pytest.mark.slow_sandbox


def test_legacy_runtime_token_and_org_keys_are_retired(config):
    assert "gh_token" not in {key.name for key in REGISTRY.keys}
    assert "gh_org_name" not in {key.name for key in REGISTRY.keys}
    with pytest.raises(KeyError):
        config.save("gh_token", "ghp_legacy")
    with pytest.raises(KeyError):
        config.save("gh_org_name", "acme")
    assert "gh_token" not in {item["key"] for item in config.view_all()["credentials"]}
    assert "gh_org_name" not in {item["key"] for item in config.view_all()["settings"]}


def test_purge_removes_legacy_entries_from_both_records_and_is_idempotent(config):
    def seed(record):
        record.entries["gh_token"] = _state.Entry(value="ghp_legacy_secret_value")
        record.entries["gh_org_name"] = _state.Entry(value="legacy-org")
        record.entries["github_app_id"] = _state.Entry(value="123")
        record.entries["tunnel_token"] = _state.Entry(value="keep-me")

    _state.modify(config.store, _state.CREDENTIALS_RECORD, seed)
    _state.modify(config.store, _state.SETTINGS_RECORD, seed)
    config.purge(["gh_token", "gh_org_name", "missing"])
    config.purge(["gh_token", "gh_org_name"])
    with config.store._tx(read_only=True) as conn:
        settings = config.store._db_get_singleton(conn, _state.SETTINGS_RECORD, _state.Record)
        credentials = config.store._db_get_singleton(conn, _state.CREDENTIALS_RECORD, _state.Record)
    assert "gh_org_name" not in settings.entries and "github_app_id" in settings.entries
    assert "gh_token" not in credentials.entries and "tunnel_token" in credentials.entries
    assert {"gh_token", "gh_org_name"} <= set(settings.seeded) | set(credentials.seeded)
    dumped = json.dumps([settings.model_dump(exclude={"entries"}), credentials.model_dump(exclude={"entries"})])
    assert "ghp_legacy_secret_value" not in dumped


def test_github_app_credentials_are_still_validated_and_stored_write_only(config):
    key = "-----BEGIN PRIVATE KEY-----\nMIIBVAIBADANBgkqhkiG9w0BAQEFAASCATMwggEvAgEAAgEA\n-----END PRIVATE KEY-----"
    saved = config.save("github_app_private_key", key, verify=False)
    assert saved["secret"] is True and "value" not in saved and config.resolve("github_app_private_key") == key
    assert config.save("github_app_id", "123456")["value"] == "123456"
    assert config.save("github_app_installation_id", "987654")["value"] == "987654"
    for name, bad in (
        ("github_app_id", "12x"),
        ("github_app_installation_id", "abc"),
        ("github_app_private_key", "not a key"),
    ):
        with pytest.raises(Rejected):
            config.save(name, bad, verify=False)


def test_github_app_invalid_key_is_not_replaced_even_without_network_verify(config):
    key = "-----BEGIN PRIVATE KEY-----\nMIIBVAIBADANBgkqhkiG9w0BAQEFAASCATMwggEvAgEAAgEA\n-----END PRIVATE KEY-----"
    config.save("github_app_private_key", key, verify=False)
    with pytest.raises(Rejected):
        config.save("github_app_private_key", "-----BEGIN PRIVATE KEY-----\nWRONG\n", verify=False)
    assert config.resolve("github_app_private_key") == key
