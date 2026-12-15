"""Factory Host SSH names prefer the canonical variables and keep legacy snapshots readable."""

from sandbox import host_ssh
from sandbox.bootstrap_config import deployment_values


def test_every_field_has_a_canonical_name_and_legacy_aliases():
    assert host_ssh.names(host_ssh.HOST) == (
        "FACTORY_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_HOST", "RESOURCE_PLANE_SSH_HOST",
    )
    assert host_ssh.names(host_ssh.USER)[0] == "FACTORY_HOST_SSH_USER"
    assert host_ssh.names(host_ssh.PORT)[0] == "FACTORY_HOST_SSH_PORT"
    assert host_ssh.names(host_ssh.KEY)[0] == "FACTORY_HOST_SSH_KEY"
    assert host_ssh.names(host_ssh.PRIVATE_KEY)[0] == "FACTORY_HOST_SSH_PRIVATE_KEY"
    assert host_ssh.names(host_ssh.PRIVATE_KEY_B64)[0] == "FACTORY_HOST_SSH_PRIVATE_KEY_B64"
    assert "FACTORY_HOST_SSH_PRIVATE_KEY_B64" not in host_ssh.DEPLOYMENT_NAMES


def test_read_prefers_the_canonical_name_then_legacy_overrides_then_resource_plane():
    assert host_ssh.read({host_ssh.HOST: "canonical", "DEPLOYMENT_HOST_SSH_HOST": "deployment",
                          "RESOURCE_PLANE_SSH_HOST": "legacy"}, host_ssh.HOST) == "canonical"
    assert host_ssh.read({"DEPLOYMENT_HOST_SSH_HOST": "deployment",
                          "RESOURCE_PLANE_SSH_HOST": "legacy"}, host_ssh.HOST) == "deployment"
    assert host_ssh.read({"RESOURCE_PLANE_SSH_HOST": "legacy"}, host_ssh.HOST) == "legacy"
    assert host_ssh.read({"FACTORY_HOST_SSH_HOST": " "}, host_ssh.HOST, "default") == "default"


def test_read_sources_prefers_canonical_in_either_mapping_then_legacy_names():
    env = {"RESOURCE_PLANE_SSH_HOST": "env-legacy"}
    dotenv = {"FACTORY_HOST_SSH_HOST": "dotenv-canonical"}
    assert host_ssh.read_sources(host_ssh.HOST, environ=env, dotenv=dotenv) == "dotenv-canonical"
    env = {"FACTORY_HOST_SSH_HOST": "env-canonical"}
    assert host_ssh.read_sources(host_ssh.HOST, environ=env, dotenv=dotenv) == "env-canonical"


def test_canonicalize_moves_legacy_fields_and_keeps_other_settings():
    values = {
        "RESOURCE_PLANE_SSH_HOST": "legacy.example.com",
        "DEPLOYMENT_HOST_SSH_USER": "deploy",
        "RESOURCE_PLANE_SSH_PORT": "2200",
        "RESOURCE_PLANE_SSH_KEY": "/old/key",
        "DEPLOYMENT_HOST_SSH_KEY": "/deployment/key",
        "FACTORY_HOST_SSH_PORT": "2222",
        "RESOURCE_PLANE_ADMIN_TOKEN": "keep-me",
    }
    assert host_ssh.canonicalize(values) == {
        host_ssh.HOST: "legacy.example.com",
        host_ssh.USER: "deploy",
        host_ssh.PORT: "2222",
        host_ssh.KEY: "/deployment/key",
        "RESOURCE_PLANE_ADMIN_TOKEN": "keep-me",
    }


def test_deployment_values_stores_only_canonical_factory_host_ssh_fields():
    values = {
        "GH_TOKEN": "token",
        "RESOURCE_PLANE_SSH_HOST": "legacy.example.com",
        "RESOURCE_PLANE_SSH_USER": "root",
        "RESOURCE_PLANE_SSH_PORT": "22",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "key-material\n",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY_B64": "encoded",
        "DEPLOYMENT_HOST_SSH_KEY": "/path",
        "MODAL_TOKENS": "runtime-only",
    }
    assert deployment_values(values) == {
        "GH_TOKEN": "token",
        host_ssh.HOST: "legacy.example.com",
        host_ssh.USER: "root",
        host_ssh.PORT: "22",
        host_ssh.PRIVATE_KEY: "key-material\n",
        host_ssh.KEY: "/path",
    }


def test_setting_reads_regular_deployment_keys_and_host_ssh_aliases():
    values = {"GH_TOKEN": "token", "DEPLOYMENT_HOST_SSH_PORT": "2222"}
    assert host_ssh.setting(values, "GH_TOKEN") == "token"
    assert host_ssh.setting(values, host_ssh.PORT) == "2222"
    assert host_ssh.setting(values, "MISSING") == ""
