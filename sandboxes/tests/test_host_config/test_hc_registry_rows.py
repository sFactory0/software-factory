"""The Host Configuration registry validates itself and the tables derived from it agree with their expectations (ADR 0148).

Decision 3: identifiers are unique, referenced identifiers exist, and a bad row fails when the module loads. Decision 2:
a copy derived from the registry is pinned here, so a change to a key shows up in a reviewed diff.
"""

import pytest

from sandbox.host_config import REGISTRY, Key, Registry
from sandbox.host_config import _connections, _pools
from sandbox.host_config._docs import render_host_config_keys
from sandbox.host_config._registry import factory_repository_launch_signal, validate_registry
from sandbox.host_config._pool_prefix import DEFAULT_PREFIXES
from sandbox.host_config import HostConfig, Rejected
from sandbox._launcher_secrets import build_sandbox_secrets


def _pool_keys():
    return (
        Key("codex_pool_prefix", "Codex prefix", type="volume-prefix", seed_env=("CODEX_PROFILE_VOLUME_PREFIX",), default="factory-codex"),
        Key("claude_pool_prefix", "Claude prefix", type="volume-prefix", seed_env=("CLAUDE_PROFILE_VOLUME_PREFIX",), default="factory-claude"),
        Key("codex_status_secret", "Codex secret", secret=True, generated=True, seed_env=("CODEX_STATUS_SECRET",)),
        Key("claude_status_secret", "Claude secret", secret=True, generated=True, seed_env=("CLAUDE_STATUS_SECRET",)),
    )


def test_factory_repository_launch_signal_uses_declared_factory_scope():
    factory = "example-org/software-factory"
    assert factory_repository_launch_signal(factory, factory) == {"FACTORY_REPOSITORY_SANDBOX": "1"}
    assert factory_repository_launch_signal("other-org/software-factory", factory) == {}
    assert factory_repository_launch_signal("example-org/my-app", factory) == {}
    assert factory_repository_launch_signal(None, factory) == {}


def test_a_registry_with_a_repeated_key_name_is_refused():
    with pytest.raises(ValueError, match="'git_name' is declared more than once"):
        validate_registry(Registry(_pool_keys() + (Key("git_name", "A"), Key("git_name", "B"))))


def test_a_registry_with_a_repeated_launch_variable_is_refused():
    keys = (Key("a", "A", launch_env="SAME"), Key("b", "B", launch_env="SAME"))
    with pytest.raises(ValueError, match="launch variable 'SAME' is declared more than once"):
        validate_registry(Registry(keys + _pool_keys()))


def test_a_registry_with_a_repeated_seed_variable_is_refused():
    keys = (Key("a", "A", seed_env=("SEED",)), Key("b", "B", seed_env=("SEED",)))
    with pytest.raises(ValueError, match="seed variable 'SEED' is declared more than once"):
        validate_registry(Registry(keys + _pool_keys()))


def test_a_connection_without_a_launch_variable_is_refused():
    with pytest.raises(ValueError, match="needs a launch variable"):
        validate_registry(Registry(_pool_keys() + (Key("orphan", "Orphan", connection=True),)))


def test_a_key_without_a_label_is_refused():
    with pytest.raises(ValueError, match="needs a name and a label"):
        validate_registry(Registry(_pool_keys() + (Key("nameless", ""),)))


@pytest.mark.parametrize("missing", ["codex_pool_prefix", "claude_status_secret"])
def test_a_sign_in_pool_that_refers_to_an_unregistered_key_is_refused(missing):
    keys = tuple(key for key in _pool_keys() if key.name != missing)
    with pytest.raises(ValueError, match=f"refers to {missing!r}, which is not registered"):
        validate_registry(Registry(keys))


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


def test_the_configuration_store_age_key_is_delivered_only_to_factory_repository_sandboxes():
    key = REGISTRY.get("age_private_key")

    assert key.launch_env == "AGE_PRIVATE_KEY"
    assert key.launch_scope == "factory-repository"  # ADR 0208 decision 1


def test_staging_key_is_a_scoped_secret_and_does_not_seed_from_the_default_age_key():
    key = REGISTRY.get("staging_age_private_key")

    assert key.secret and not key.exportable and key.type == "age-private-key"
    assert key.launch_env == "STAGING_AGE_PRIVATE_KEY"
    assert key.launch_scope == "factory-repository"
    assert key.seed_env == ()


def test_the_sign_in_pool_variables_are_the_seed_variables_of_their_keys():
    assert _pools.VARIABLES == {
        "codex": ("CODEX_PROFILE_VOLUME_PREFIX", "CODEX_STATUS_SECRET"),
        "claude": ("CLAUDE_PROFILE_VOLUME_PREFIX", "CLAUDE_STATUS_SECRET"),
    }
    assert set(_pools.VARIABLES) == set(DEFAULT_PREFIXES)


def test_the_rendered_key_table_has_one_row_per_registered_key_in_order():
    rows = [line for line in render_host_config_keys().splitlines() if line.startswith("| `")]
    assert [row.split("|")[1].strip() for row in rows] == [f"`{key.name}`" for key in REGISTRY.keys]


def test_the_rendered_key_table_never_carries_a_value_or_a_default():
    text = render_host_config_keys()
    assert all(key.default not in text for key in REGISTRY.keys if isinstance(key.default, str))
    assert "AGE-SECRET-KEY" not in text


def test_launch_scope_is_interpreted_from_any_registry_key_declaration(config):
    scoped = Key("scoped_value", "Scoped value", launch_env="SCOPED_VALUE", default="present", launch_scope="factory-repository")
    host = HostConfig(store=config.store, registry=Registry((scoped,)))

    factory = "example-org/software-factory"
    assert host.launch_env(factory, factory) == {"SCOPED_VALUE": "present"}
    assert host.launch_env("other-org/software-factory", factory) == {"SCOPED_VALUE": None}
    assert host.launch_env("example-org/some-project", factory) == {"SCOPED_VALUE": None}


def test_secret_composition_honors_a_scope_on_an_unrelated_registry_key(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    monkeypatch.setattr(
        "sandbox.host_config.REGISTRY",
        Registry((Key("unrelated", "Unrelated", launch_env="UNRELATED_SCOPED_VALUE", launch_scope="factory-repository"),)),
    )
    dotenv = tmp_path / ".env"
    dotenv.write_text("UNRELATED_SCOPED_VALUE=present\n")

    factory = "example-org/software-factory"
    assert build_sandbox_secrets(dotenv, target_repository_name="example-org/some-project", factory_repository=factory).secrets == []
    assert build_sandbox_secrets(dotenv, target_repository_name=factory, factory_repository=factory).env == {"UNRELATED_SCOPED_VALUE": "present"}
