"""The Host Configuration registry validates itself and the tables derived from it agree with their expectations (ADR 0148).

Decision 3: identifiers are unique, referenced identifiers exist, and a bad row fails when the module loads. Decision 2:
a copy derived from the registry is pinned here, so a change to a key shows up in a reviewed diff.
"""

import pytest

from sandbox.host_config import REGISTRY, Key, Registry
from sandbox.host_config import _connections
from sandbox.host_config._docs import render_host_config_keys
from sandbox.host_config._registry import admin_launch_signal, validate_registry
from sandbox.host_config import HostConfig, Rejected
from sandbox._launcher_secrets import build_sandbox_secrets


def _sample_keys():
    return (
        Key("sample_a", "Sample A", seed_env=("SAMPLE_A",), default="a"),
        Key("sample_b", "Sample B", seed_env=("SAMPLE_B",), default="b"),
    )


def test_admin_launch_signal_follows_the_admin_flag_only():
    assert admin_launch_signal(True) == {"ADMIN_SANDBOX": "1"}
    assert admin_launch_signal(False) == {}


def test_a_registry_with_a_repeated_key_name_is_refused():
    with pytest.raises(ValueError, match="'git_name' is declared more than once"):
        validate_registry(Registry(_sample_keys() + (Key("git_name", "A"), Key("git_name", "B"))))


def test_a_registry_with_a_repeated_launch_variable_is_refused():
    keys = (Key("a", "A", launch_env="SAME"), Key("b", "B", launch_env="SAME"))
    with pytest.raises(ValueError, match="launch variable 'SAME' is declared more than once"):
        validate_registry(Registry(keys + _sample_keys()))


def test_a_registry_with_a_repeated_seed_variable_is_refused():
    keys = (Key("a", "A", seed_env=("SEED",)), Key("b", "B", seed_env=("SEED",)))
    with pytest.raises(ValueError, match="seed variable 'SEED' is declared more than once"):
        validate_registry(Registry(keys + _sample_keys()))


def test_a_connection_without_a_launch_variable_is_refused():
    with pytest.raises(ValueError, match="needs a launch variable"):
        validate_registry(Registry(_sample_keys() + (Key("orphan", "Orphan", connection=True),)))


def test_a_key_without_a_label_is_refused():
    with pytest.raises(ValueError, match="needs a name and a label"):
        validate_registry(Registry(_sample_keys() + (Key("nameless", ""),)))


def test_the_retired_working_volume_prefix_keys_are_absent():
    names = {key.name for key in REGISTRY.keys}
    assert not names & {"codex_pool_prefix", "claude_pool_prefix"}
    assert all(key.type != "volume-prefix" for key in REGISTRY.keys)


def test_the_removed_factory_test_user_keys_type_and_section_are_absent():
    names = {key.name for key in REGISTRY.keys}
    assert not names & {
        "factory_test_user_enabled", "factory_test_user_email", "factory_test_user_name", "factory_test_user_password",
    }
    assert all(key.type != "boolean" and key.section != "workspace" for key in REGISTRY.keys)


def test_the_connection_overlay_is_derived_from_the_declared_connections():
    assert _connections._VARIABLES == {
        "CLOUDFLARE_TUNNEL_TOKEN": "tunnel_token",
        "AGE_PRIVATE_KEY": "age_private_key",
        "EXA_API_KEY": "exa_api_key",
        "CONTEXT7_API_KEY": "context7_api_key",
        "RESOURCE_PLANE_ADMIN_TOKEN": "resource_plane_admin_token",
        "STAGING_AGE_PRIVATE_KEY": "staging_age_private_key",
        "RESOURCE_PLANE_DOMAIN": "resource_plane_domain",
    }
    assert {key.name for key in REGISTRY.keys if key.connection} == set(_connections._VARIABLES.values())


def test_exa_and_context7_are_host_wide_secret_connections():
    for name, variable in (("exa_api_key", "EXA_API_KEY"), ("context7_api_key", "CONTEXT7_API_KEY")):
        key = REGISTRY.get(name)
        assert key.secret and key.connection and not key.exportable
        assert key.seed_env == (variable,) and key.launch_env == variable
        with pytest.raises(Rejected, match="no spaces"):
            key.validate("two words")


def test_the_configuration_store_age_key_is_delivered_only_to_admin_sandboxes():
    key = REGISTRY.get("age_private_key")

    assert key.launch_env == "AGE_PRIVATE_KEY"
    assert key.launch_scope == "admin"  # ADR 0208 decision 1, amended 2026-12-30


def test_staging_key_is_a_scoped_secret_and_does_not_seed_from_the_default_age_key():
    key = REGISTRY.get("staging_age_private_key")

    assert key.secret and not key.exportable and key.type == "age-private-key"
    assert key.launch_env == "STAGING_AGE_PRIVATE_KEY"
    assert key.launch_scope == "admin"
    assert key.seed_env == ()


def test_the_rendered_key_table_has_one_row_per_registered_key_in_order():
    rows = [line for line in render_host_config_keys().splitlines() if line.startswith("| `")]
    assert [row.split("|")[1].strip() for row in rows] == [f"`{key.name}`" for key in REGISTRY.keys]


def test_the_rendered_key_table_never_carries_a_value_or_a_default():
    text = render_host_config_keys()
    assert all(key.default not in text for key in REGISTRY.keys if isinstance(key.default, str))
    assert "AGE-SECRET-KEY" not in text


def test_launch_scope_is_interpreted_from_any_registry_key_declaration(config):
    scoped = Key("scoped_value", "Scoped value", launch_env="SCOPED_VALUE", default="present", launch_scope="admin")
    host = HostConfig(store=config.store, registry=Registry((scoped,)))

    assert host.launch_env(admin=True) == {"SCOPED_VALUE": "present"}
    assert host.launch_env(admin=False) == {"SCOPED_VALUE": None}


def test_secret_composition_honors_a_scope_on_an_unrelated_registry_key(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    monkeypatch.setattr(
        "sandbox.host_config.REGISTRY",
        Registry((Key("unrelated", "Unrelated", launch_env="UNRELATED_SCOPED_VALUE", launch_scope="admin"),)),
    )
    dotenv = tmp_path / ".env"
    dotenv.write_text("UNRELATED_SCOPED_VALUE=present\n")

    assert build_sandbox_secrets(dotenv).secrets == []
    assert build_sandbox_secrets(dotenv, admin=True).env == {"UNRELATED_SCOPED_VALUE": "present"}
