"""Launch paths on a Factory Host or Local Factory use store values; local CLI launches keep the environment."""

from unittest.mock import MagicMock

import pytest

from host_config_support import ED25519, OTHER_ED25519, SECRET
from sandbox import host_config
from sandbox._launcher_secrets import build_sandbox_secrets
from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from shared.image import load_ssh_pub_key


@pytest.fixture
def host(config, monkeypatch):
    """The Factory Host: FACTORY_BACKEND_LOCAL is set and the default store is the isolated one."""
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    set_default_store(config.store)
    yield config
    set_default_store(None)


@pytest.fixture
def dotenv(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "DEFAULT_GIT_NAME=Old Dotenv\nDEFAULT_TIMEZONE=Asia/Tokyo\nMODAL_SANDBOX_TUNNEL_DOMAIN=old.example.com\n"
        "SSH_AUTHORIZED_KEY=old-dotenv-key\nUNRELATED_SETTING=kept\nTEST_TOKEN=old-dotenv-token\n"
    )
    return path


def secrets(dotenv, **options):
    built = build_sandbox_secrets(dotenv, **options)
    return built[0] if built else {}


def test_host_launch_secrets_use_store_values_over_dotenv_and_environment(host, dotenv, monkeypatch):
    monkeypatch.setenv("DEFAULT_GIT_NAME", "Old Process")
    host.save("git_name", "Ada")
    host.save("timezone", "Europe/Berlin")
    host.save("tunnel_domain", "new.example.com")
    host.save("ssh_public_key", ED25519)
    host.save("test_token", SECRET)
    data = secrets(dotenv, host_config=True)
    assert data["DEFAULT_GIT_NAME"] == "Ada" and data["DEFAULT_TIMEZONE"] == "Europe/Berlin"
    assert data["MODAL_SANDBOX_TUNNEL_DOMAIN"] == "new.example.com" and data["SSH_AUTHORIZED_KEY"] == ED25519
    assert data["TEST_TOKEN"] == SECRET and data["UNRELATED_SETTING"] == "kept"  # unrelated keys pass through
    missing = dotenv.with_name("absent.env")  # no dotenv: the process-environment passthrough is overridden too
    assert secrets(missing, host_config=True)["DEFAULT_GIT_NAME"] == "Ada"


def test_a_stale_dotenv_never_overrides_the_store_and_a_removal_removes_the_variable(host, dotenv, monkeypatch):
    host.save("git_name", "Ada")
    host.remove("timezone")
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Asia/Tokyo")
    data = secrets(dotenv, host_config=True)
    assert data["DEFAULT_GIT_NAME"] == "Ada"
    assert "DEFAULT_TIMEZONE" not in data and "MODAL_SANDBOX_TUNNEL_DOMAIN" not in data and "TEST_TOKEN" not in data
    only_env = dotenv.with_name("only.env")
    only_env.write_text("DEFAULT_TIMEZONE=Asia/Tokyo\n")
    assert "DEFAULT_TIMEZONE" not in secrets(only_env, host_config=True)


def test_the_ssh_key_falls_back_to_the_tracked_file_in_launch_secrets(host, dotenv):
    assert secrets(dotenv, host_config=True)["SSH_AUTHORIZED_KEY"] == load_ssh_pub_key()


def test_a_first_launch_imports_the_environment_once_and_a_later_removal_sticks(host, dotenv, monkeypatch):
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Berlin")
    assert secrets(dotenv, host_config=True)["DEFAULT_TIMEZONE"] == "Europe/Berlin"
    host.remove("timezone")
    assert "DEFAULT_TIMEZONE" not in secrets(dotenv, host_config=True)


def test_launches_without_the_flag_or_off_the_host_keep_the_environment(host, dotenv, monkeypatch):
    host.save("git_name", "Ada")
    assert secrets(dotenv)["DEFAULT_GIT_NAME"] == "Old Dotenv"
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
    assert secrets(dotenv, host_config=True)["DEFAULT_GIT_NAME"] == "Old Dotenv"


def test_launcher_defaults_read_the_store_on_the_host_and_the_environment_off_it(host, tmp_path, monkeypatch):
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.delenv(variable, raising=False)  # the local fallback prefers these over DEFAULT_GIT_NAME
    monkeypatch.setenv("DEFAULT_GIT_NAME", "Env Name")
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Asia/Tokyo")
    monkeypatch.setenv("MODAL_SANDBOX_TUNNEL_DOMAIN", "env.example.com")
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock())
    fallback_env = lambda: "from-environment"  # noqa: E731
    host.save("git_name", "Ada")
    host.save("git_email", "ada@example.com")
    host.save("timezone", "Europe/Berlin")
    host.save("tunnel_domain", "store.example.com")
    host.save("ssh_public_key", OTHER_ED25519)
    assert launcher.load_pubkey_fn() == OTHER_ED25519
    assert launcher.resolve_git_identity_fn() == {
        "GIT_AUTHOR_NAME": "Ada", "GIT_COMMITTER_NAME": "Ada", "DEFAULT_GIT_NAME": "Ada",
        "GIT_AUTHOR_EMAIL": "ada@example.com", "GIT_COMMITTER_EMAIL": "ada@example.com", "DEFAULT_GIT_EMAIL": "ada@example.com",
    }
    assert host_config.timezone(fallback_env) == "Europe/Berlin"
    assert host_config.tunnel_domain(fallback_env) == "store.example.com"
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL")
    assert launcher.load_pubkey_fn() == load_ssh_pub_key()
    assert launcher.resolve_git_identity_fn()["DEFAULT_GIT_NAME"] == "Env Name"
    assert host_config.timezone(fallback_env) == "from-environment"
    assert host_config.tunnel_domain(fallback_env) == "from-environment"


def test_a_host_with_nothing_saved_has_no_maintainer_timezone_and_no_identity(host):
    assert host_config.timezone(lambda: "Asia/Kolkata") == "UTC"
    assert host_config.git_identity(lambda: {"DEFAULT_GIT_NAME": "from-git-config"}) == {}
    assert host_config.tunnel_domain(lambda: "env.example.com") == ""
    assert host_config.ssh_public_key(lambda: "never-used") == load_ssh_pub_key()


def launch_options(monkeypatch, tmp_path, *, on_host, **args):
    captured = []
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("modal.Sandbox.create", MagicMock(side_effect=RuntimeError("stop after secrets")))
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: MagicMock(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kw: captured.append(kw) or [])
    if on_host:
        monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(), resolve_provenance_fn=lambda _: {})
    with pytest.raises(RuntimeError, match="stop after secrets"):
        launcher.launch(LaunchRequest(name="box", **args))
    return captured[0]


@pytest.mark.parametrize("args, on_host, expected", [
    ({}, True, True),
    ({"from_snapshot": "im-snapshot"}, True, True),
    ({}, False, False),
])
def test_host_launches_ask_for_host_configuration_and_local_cli_launches_do_not(monkeypatch, tmp_path, args, on_host, expected):
    options = launch_options(monkeypatch, tmp_path, on_host=on_host, **args)
    assert bool(options.get("host_config")) is expected


def test_testing_launch_for_factory_baseline_keeps_factory_repository_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("GH_TOKEN", "not-a-real-token")
    monkeypatch.setenv("GH_ORG_NAME", "example-org")

    options = launch_options(
        monkeypatch, tmp_path, on_host=False, repo="example-org/software-factory", testing=True,
    )

    assert options["target_repository_name"] == "software-factory"


def test_snapshot_launch_without_a_repository_fails_closed(monkeypatch, tmp_path):
    options = launch_options(monkeypatch, tmp_path, on_host=True, from_snapshot="im-snapshot")

    assert options["target_repository_name"] is None


def test_factory_repository_launch_gets_the_saved_resource_plane_token(host, dotenv):
    host.save("resource_plane_admin_token", SECRET)

    data = secrets(dotenv, host_config=True, target_repository_name="software-factory")

    assert data["RESOURCE_PLANE_ADMIN_TOKEN"] == SECRET


def test_factory_repository_launch_gets_both_saved_age_keys(host, dotenv):
    from connection_support import age_key

    host.save("age_private_key", age_key(5))
    host.save("staging_age_private_key", age_key(11))

    data = secrets(dotenv, host_config=True, target_repository_name="software-factory")

    assert data["AGE_PRIVATE_KEY"] == age_key(5)
    assert data["STAGING_AGE_PRIVATE_KEY"] == age_key(11)


@pytest.mark.parametrize("target_repository_name", ["my-project", None])
def test_project_and_standalone_launches_drop_staging_age_key(host, dotenv, target_repository_name):
    from connection_support import age_key

    host.save("staging_age_private_key", age_key(11))
    dotenv.write_text(dotenv.read_text() + f"STAGING_AGE_PRIVATE_KEY={age_key(11)}\n")

    data = secrets(dotenv, host_config=True, target_repository_name=target_repository_name)

    assert "STAGING_AGE_PRIVATE_KEY" not in data


def test_missing_staging_age_key_is_simply_absent(host, dotenv):
    from connection_support import age_key

    dotenv.write_text(dotenv.read_text() + f"STAGING_AGE_PRIVATE_KEY={age_key(11)}\n")
    data = secrets(dotenv, host_config=True, target_repository_name="software-factory")

    assert "STAGING_AGE_PRIVATE_KEY" not in data


@pytest.mark.parametrize("target_repository_name", ["my-project", None])
def test_project_and_standalone_launches_drop_resource_plane_token(host, dotenv, target_repository_name):
    host.save("resource_plane_admin_token", SECRET)

    data = secrets(dotenv, host_config=True, target_repository_name=target_repository_name)

    assert "RESOURCE_PLANE_ADMIN_TOKEN" not in data


def test_scratch_builder_launch_drops_token_from_dotenv(host, tmp_path):
    host.save("resource_plane_admin_token", SECRET)
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"RESOURCE_PLANE_ADMIN_TOKEN={SECRET}\n")

    assert "RESOURCE_PLANE_ADMIN_TOKEN" not in secrets(dotenv, host_config=True, target_repository_name=None)


def test_local_project_launch_filters_scoped_values_without_host_config(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"RESOURCE_PLANE_ADMIN_TOKEN={SECRET}\n")

    assert "RESOURCE_PLANE_ADMIN_TOKEN" not in secrets(dotenv, target_repository_name="my-project")
