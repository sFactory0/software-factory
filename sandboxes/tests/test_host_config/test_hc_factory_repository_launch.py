"""The scoped Factory Host Connection and marker a factory-repository launch receives (ADR 0220)."""

from __future__ import annotations

from sandbox._launcher_secrets import factory_repository_launch_env


def test_factory_repository_launch_env_delivers_only_the_host_connection_and_marker(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "FACTORY_HOST_SSH_HOST=factory.example.com\nFACTORY_HOST_SSH_USER=root\n"
        "FACTORY_HOST_SSH_PORT=2222\nFACTORY_HOST_SSH_KEY=.secrets/ssh\n"
        "FACTORY_HOST_SSH_PRIVATE_KEY=key-material\nFACTORY_HOST_KNOWN_HOSTS=pin\n"
        "WEB_UI_PASSWORD=private-password\nGH_TOKEN=token\nAGE_PRIVATE_KEY=age-key\n"
        "STAGING_AGE_PRIVATE_KEY=staging-key\nRESOURCE_PLANE_ADMIN_TOKEN=admin\nEXA_API_KEY=exa\n"
    )
    data = factory_repository_launch_env(
        dotenv,
        target_repository_name="example-org/software-factory",
        factory_repository="example-org/software-factory",
    )
    assert data == {
        "FACTORY_HOST_SSH_HOST": "factory.example.com",
        "FACTORY_HOST_SSH_USER": "root",
        "FACTORY_HOST_SSH_PORT": "2222",
        "FACTORY_HOST_SSH_KEY": ".secrets/ssh",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "key-material",
        "FACTORY_HOST_KNOWN_HOSTS": "pin",
        "FACTORY_REPOSITORY_SANDBOX": "1",
    }
    for target in ("example-org/my-project", None, "other-org/software-factory"):
        assert factory_repository_launch_env(
            dotenv, target_repository_name=target, factory_repository="example-org/software-factory"
        ) == {}


def test_factory_repository_launch_env_requires_gh_org_name_in_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("FACTORY_HOST_SSH_HOST=factory.example.com\nGH_ORG=example-org\n")
    assert factory_repository_launch_env(dotenv, target_repository_name="example-org/software-factory") == {}
    dotenv.write_text("FACTORY_HOST_SSH_HOST=factory.example.com\nGH_ORG_NAME=example-org\n")
    data = factory_repository_launch_env(dotenv, target_repository_name="example-org/software-factory")
    assert data["FACTORY_HOST_SSH_HOST"] == "factory.example.com"
    assert data["FACTORY_REPOSITORY_SANDBOX"] == "1"


def test_factory_repository_launch_env_uses_the_saved_connection_on_the_host(tmp_path, monkeypatch):
    from sandbox.host_config._factory_host import Connection, HostKey

    connection = Connection(
        host="saved.example.com",
        user="deploy",
        port=2200,
        private_key="saved-key",
        keys=[HostKey(key_type="ssh-ed25519", public_key="AAAA", fingerprint="SHA256:abc")],
    )
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("sandbox.host_config._factory_host.load", lambda config=None: connection)
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "FACTORY_HOST_SSH_HOST=bootstrap.example.com\nFACTORY_HOST_SSH_PRIVATE_KEY=bootstrap-key\n"
        "FACTORY_HOST_SSH_KEY=.secrets/old\n"
    )

    data = factory_repository_launch_env(
        dotenv,
        target_repository_name="example-org/software-factory",
        factory_repository="example-org/software-factory",
        host_config=True,
    )

    assert data["FACTORY_HOST_SSH_HOST"] == "saved.example.com"
    assert data["FACTORY_HOST_SSH_USER"] == "deploy"
    assert data["FACTORY_HOST_SSH_PORT"] == "2200"
    assert data["FACTORY_HOST_SSH_PRIVATE_KEY"] == "saved-key"
    assert "ssh-ed25519 AAAA" in data["FACTORY_HOST_KNOWN_HOSTS"]
    assert "FACTORY_HOST_SSH_KEY" not in data
    assert data["FACTORY_REPOSITORY_SANDBOX"] == "1"
