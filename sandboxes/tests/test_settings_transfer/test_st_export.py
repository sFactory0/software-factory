"""A Settings Export is an allowlist read of non-secret records: no credential can be in it (ADR 0130 decision 2)."""

import json

import pytest

from sandbox.host_config import HostConfig, Key
from sandbox.host_config import _state
from st_support import CREDENTIAL, OTHER_CREDENTIAL, PREFIX_KEY, registry

pytestmark = pytest.mark.slow_sandbox


def fill_everything(store):
    config = HostConfig(store)
    config.save("git_name", "Ada Lovelace")
    config.save("timezone", "Europe/Berlin")
    config.save("test_token", CREDENTIAL)
    store.save_factory_settings("codex-luna", None, None, None)
    return config


def test_export_contains_no_credential_however_the_store_is_filled(store, make_transfer, host_registry):
    config = fill_everything(store)
    # A credential that somehow sits in the settings record, and one that lives only in the credentials record.
    _state.modify(store, _state.SETTINGS_RECORD, lambda record: record.entries.update(
        test_token=_state.Entry(value=OTHER_CREDENTIAL)))
    assert config.resolve("test_token") == CREDENTIAL

    text = json.dumps(make_transfer(store).export())
    assert CREDENTIAL not in text and OTHER_CREDENTIAL not in text
    assert "test_token" not in text and "host_credentials" not in text


def test_export_lists_exactly_the_stored_non_secret_settings(store, make_transfer):
    fill_everything(store)
    exported = make_transfer(store).export()
    assert exported["kind"] == "software-factory-settings-export" and exported["schema_version"] == 5
    assert set(exported["sections"]) == {"host_settings", "factory_settings", "orchestration_spec", "quota_refresher"}
    assert exported["sections"]["host_settings"] == {"git_name": "Ada Lovelace", "timezone": "Europe/Berlin"}
    assert exported["sections"]["orchestration_spec"]["customized"] == {"writing_model": {"selected": "codex-luna"}}
    assert exported["sections"]["orchestration_spec"]["writing_delta"] == {"overrides": [], "additions": [], "hidden": []}
    assert "model_fallback" not in exported["sections"]
    assert exported["sections"]["factory_settings"]["default_repository"] is None  # saved as "no preselection"


def test_defaults_that_were_never_stored_are_not_exported(store, make_transfer):
    assert make_transfer(store).export()["sections"]["host_settings"] == {}


def test_spec_sections_never_saved_are_explicitly_marked_following(store, make_transfer):
    spec = make_transfer(store).export()["sections"]["orchestration_spec"]
    assert spec["customized"] == {}
    # models.writing travels as its empty delta; the retired models bookkeeping is not listed.
    assert spec["following"] == ["t3", "writing_model", "prompts", "opencode"]
    assert spec["writing_delta"] == {"overrides": [], "additions": [], "hidden": []}


def test_a_key_added_by_a_later_slice_is_exported_without_any_change_here(tmp_path, monkeypatch, make_transfer):
    from sandbox.apps._store import FactoryStateStore

    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", registry(PREFIX_KEY))
    store = FactoryStateStore(tmp_path / "later")
    HostConfig(store).save("pool_prefix", "team-a")
    assert make_transfer(store).export()["sections"]["host_settings"] == {"pool_prefix": "team-a"}


def test_a_key_flagged_secret_is_never_exportable_even_when_declared_so():
    key = Key("leaky", "Leaky", secret=True, exportable=True)
    assert key.exportable is False


def test_export_excludes_the_unexportable_non_secret_keys(tmp_path, monkeypatch, make_transfer):
    from sandbox.apps._store import FactoryStateStore

    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", registry(Key("local_only", "Local only", exportable=False)))
    store = FactoryStateStore(tmp_path / "x")
    HostConfig(store).save("local_only", "stays here")
    assert "local_only" not in make_transfer(store).export()["sections"]["host_settings"]


def test_a_default_repository_that_was_never_saved_is_left_out(store, make_transfer):
    assert "default_repository" not in make_transfer(store).export()["sections"]["factory_settings"]
