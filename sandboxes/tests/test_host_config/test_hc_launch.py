"""Launch paths on a Factory Host or Local Factory use store values; local CLI launches keep the environment."""

import json
from unittest.mock import MagicMock

import pytest

from connection_support import TUNNEL_TOKEN, age_key
from host_config_support import ED25519, OTHER_ED25519, SECRET
from sandbox import host_config
from sandbox._launcher_secrets import LaunchSecrets, build_sandbox_secrets
from sandbox.apps._store import set_default_store
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from shared.image import load_ssh_pub_key

pytestmark = pytest.mark.slow_sandbox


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
    return built.env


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
    assert data["TEST_TOKEN"] == SECRET and "UNRELATED_SETTING" not in data  # only declared names pass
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


def launch_options(monkeypatch, tmp_path, *, on_host, captured_tags=None, gh_org_name=None, **args):
    captured = []
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    def stop_create(*_a, **kw):
        if captured_tags is not None:
            captured_tags.append(kw.get("tags", {}))
        raise RuntimeError("stop after secrets")
    monkeypatch.setattr("modal.Sandbox.create", stop_create)
    monkeypatch.setattr(
        "sandbox.launcher.resolve_factory_credentials",
        lambda **kw: MagicMock(gh_token=None, gh_org_name=gh_org_name, extra_env={}),
    )
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kw: captured.append(kw) or LaunchSecrets(env={}, secrets=[]))
    if args.get("from_snapshot"):
        monkeypatch.setattr(
            "sandbox.snapshots.get_snapshot",
            lambda image_id, **_kw: {
                "image_id": image_id,
                "launch_config": {
                    "vm": False, "memory": None, "modal": False, "sops": False,
                    "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                    "xfce": False, "xfce_port": 3000, "xfce_password": None,
                    "testing": False, "repo": None, "github_branch": None,
                },
            },
        )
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

    options = launch_options(
        monkeypatch, tmp_path, on_host=False, gh_org_name="example-org",
        repo="example-org/software-factory", testing=True,
    )

    assert options["target_repository_name"] == "example-org/software-factory"


def test_snapshot_launch_without_a_repository_fails_closed(monkeypatch, tmp_path):
    options = launch_options(monkeypatch, tmp_path, on_host=True, from_snapshot="im-snapshot")

    assert options["target_repository_name"] is None


@pytest.mark.parametrize("identity, expected_repository, expected_owner", [
    ("example-org/software-factory", "software-factory", "example-org"),
    ("example-org/another-project", "another-project", "example-org"),
    (None, None, None),
])
def test_snapshot_launch_scope_uses_saved_repository_or_fails_closed(
    monkeypatch, tmp_path, identity, expected_repository, expected_owner,
):
    monkeypatch.setattr("sandbox.launcher._snapshot_repository_identity", lambda _: identity)
    captured_tags = []

    options = launch_options(
        monkeypatch, tmp_path, on_host=True, captured_tags=captured_tags, from_snapshot="im-snapshot",
    )

    assert options["target_repository_name"] == identity
    assert captured_tags[0].get("repository") == expected_repository
    assert captured_tags[0].get("repository_owner") == expected_owner


def test_factory_repository_launch_gets_the_saved_resource_plane_token(host, dotenv):
    host.save("resource_plane_admin_token", SECRET)

    data = secrets(dotenv, host_config=True, target_repository_name="example-org/software-factory", factory_repository="example-org/software-factory")

    assert data["RESOURCE_PLANE_ADMIN_TOKEN"] == SECRET


def test_factory_repository_launch_gets_both_saved_age_keys(host, dotenv):
    from connection_support import age_key

    host.save("age_private_key", age_key(5))
    host.save("staging_age_private_key", age_key(11))

    data = secrets(dotenv, host_config=True, target_repository_name="example-org/software-factory", factory_repository="example-org/software-factory")

    assert data["AGE_PRIVATE_KEY"] == age_key(5)
    assert data["STAGING_AGE_PRIVATE_KEY"] == age_key(11)


@pytest.mark.parametrize("target_repository_name", ["example-org/my-project", None])
def test_project_and_standalone_launches_drop_staging_age_key(host, dotenv, target_repository_name):
    from connection_support import age_key

    host.save("staging_age_private_key", age_key(11))
    dotenv.write_text(dotenv.read_text() + f"STAGING_AGE_PRIVATE_KEY={age_key(11)}\n")

    data = secrets(dotenv, host_config=True, target_repository_name=target_repository_name)

    assert "STAGING_AGE_PRIVATE_KEY" not in data


def test_missing_staging_age_key_is_simply_absent(host, dotenv):
    from connection_support import age_key

    dotenv.write_text(dotenv.read_text() + f"STAGING_AGE_PRIVATE_KEY={age_key(11)}\n")
    data = secrets(dotenv, host_config=True, target_repository_name="example-org/software-factory", factory_repository="example-org/software-factory")

    assert "STAGING_AGE_PRIVATE_KEY" not in data


def test_saved_exa_and_context7_keys_replace_captured_values_and_removal_clears_them(host, dotenv):
    dotenv.write_text(dotenv.read_text() + "EXA_API_KEY=captured-exa\nCONTEXT7_API_KEY=captured-context7\n")
    host.save("exa_api_key", "current-exa")
    host.save("context7_api_key", "current-context7")

    data = secrets(dotenv, host_config=True)

    assert data["EXA_API_KEY"] == "current-exa"
    assert data["CONTEXT7_API_KEY"] == "current-context7"
    host.remove("exa_api_key")
    host.remove("context7_api_key")
    data = secrets(dotenv, host_config=True)
    assert "EXA_API_KEY" not in data and "CONTEXT7_API_KEY" not in data


@pytest.mark.parametrize("target_repository_name", ["example-org/my-project", None])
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

    assert "RESOURCE_PLANE_ADMIN_TOKEN" not in secrets(dotenv, target_repository_name="example-org/my-project")


def test_the_dashboard_login_is_never_delivered_to_a_sandbox(dotenv, tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "WEB_UI_USERNAME=operator\nWEB_UI_PASSWORD=private-password\n"
        "STAGING_WEB_UI_USERNAME=staging\nSTAGING_WEB_UI_PASSWORD=staging-password\n"
        "GH_TOKEN=token\n"
    )

    data = secrets(
        dotenv,
        target_repository_name="example-org/software-factory",
        factory_repository="example-org/software-factory",
    )

    assert "GH_TOKEN" not in data and "GITHUB_TOKEN" not in data
    assert not set(data) & {
        "WEB_UI_USERNAME", "WEB_UI_PASSWORD",
        "STAGING_WEB_UI_USERNAME", "STAGING_WEB_UI_PASSWORD",
    }


def test_a_repository_environment_cannot_smuggle_operator_credentials(dotenv):
    from sandbox._launcher_secrets import filter_repository_env

    filtered = filter_repository_env(
        {
            "APP_SETTING": "kept",
            "WEB_UI_PASSWORD": "operator",
            "FACTORY_HOST_SSH_PRIVATE_KEY": "key",
            "RESOURCE_PLANE_SSH_PRIVATE_KEY": "legacy-key",
            "FACTORY_API_TOKEN": "stale",
            "AGE_RECIPIENT": "age1attacker",
        }
    )

    assert filtered == {"APP_SETTING": "kept"}


def test_a_lookalike_owner_never_receives_the_factory_scoped_credentials(host, dotenv):
    from connection_support import age_key

    host.save("resource_plane_admin_token", SECRET)
    host.save("staging_age_private_key", age_key(11))

    data = secrets(
        dotenv,
        host_config=True,
        target_repository_name="other-org/software-factory",
        factory_repository="example-org/software-factory",
    )

    assert "RESOURCE_PLANE_ADMIN_TOKEN" not in data
    assert "STAGING_AGE_PRIVATE_KEY" not in data


def test_project_and_standalone_launches_never_inherit_the_bootstrap_factory_host_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "FACTORY_HOST_SSH_HOST=factory.example.com\nFACTORY_HOST_SSH_USER=root\n"
        "FACTORY_HOST_SSH_PORT=22\nFACTORY_HOST_SSH_KEY=.secrets/ssh\n"
        "FACTORY_HOST_SSH_PRIVATE_KEY=key-material\nFACTORY_HOST_KNOWN_HOSTS=pin\n"
        "DEPLOYMENT_HOST_SSH_KEY=also-key-material\nRESOURCE_PLANE_SSH_PRIVATE_KEY=legacy-key-material\n"
    )
    for target in ("example-org/my-project", None):
        data = secrets(
            dotenv,
            target_repository_name=target,
            factory_repository="example-org/software-factory",
        )
        assert not set(data) & {
            "FACTORY_HOST_SSH_HOST", "FACTORY_HOST_SSH_USER", "FACTORY_HOST_SSH_PORT",
            "FACTORY_HOST_SSH_KEY", "FACTORY_HOST_SSH_PRIVATE_KEY", "FACTORY_HOST_KNOWN_HOSTS",
            "DEPLOYMENT_HOST_SSH_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY",
        }
    factory = secrets(
        dotenv,
        target_repository_name="example-org/software-factory",
        factory_repository="example-org/software-factory",
    )
    assert factory["FACTORY_HOST_SSH_HOST"] == "factory.example.com"
    assert factory["FACTORY_HOST_SSH_PRIVATE_KEY"] == "key-material"
    lookalike = secrets(
        dotenv,
        target_repository_name="other-org/software-factory",
        factory_repository="example-org/software-factory",
    )
    assert "FACTORY_HOST_SSH_HOST" not in lookalike


# -- ADR 0208: a project sandbox holds no age private key, and each launch secret follows its request ----------------

PROJECT = "example-org/my-project"
FACTORY = "example-org/software-factory"


def _recipient(private_key: str) -> str:
    from pyrage.x25519 import Identity

    return str(Identity.from_str(private_key).to_public())


def _local_key_material(dotenv):
    dotenv.write_text(
        f"AGE_PRIVATE_KEY={age_key(5)}\nSOPS_AGE_KEY={age_key(5)}\n"
        "MODAL_TOKENS=[]\nCLOUDFLARE_TUNNEL_TOKEN=captured-tunnel\n"
    )


def test_a_project_sandbox_on_a_host_gets_the_recipient_and_no_age_key_or_modal_profile(host, dotenv):
    host.save("age_private_key", age_key(5))
    _local_key_material(dotenv)

    data = secrets(dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY)

    assert not set(data) & {"AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "MODAL_TOKENS"}
    assert data["AGE_RECIPIENT"] == _recipient(age_key(5))


def test_a_project_sandbox_from_a_local_cli_gets_the_recipient_and_no_age_key(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    _local_key_material(dotenv)

    data = secrets(dotenv, target_repository_name=PROJECT, factory_repository=FACTORY)

    assert not set(data) & {"AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "MODAL_TOKENS"}
    assert data["AGE_RECIPIENT"] == _recipient(age_key(5))


def test_a_factory_repository_sandbox_keeps_both_age_keys_and_the_recipient(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"AGE_PRIVATE_KEY={age_key(5)}\nSOPS_AGE_KEY={age_key(5)}\nSTAGING_AGE_PRIVATE_KEY={age_key(11)}\n")

    data = secrets(dotenv, target_repository_name=FACTORY, factory_repository=FACTORY)

    assert data["AGE_PRIVATE_KEY"] == age_key(5) and data["SOPS_AGE_KEY"] == age_key(5)
    assert data["STAGING_AGE_PRIVATE_KEY"] == age_key(11)
    assert data["AGE_RECIPIENT"] == _recipient(age_key(5))


def test_no_recipient_is_sent_without_a_configured_key(host, dotenv):
    data = secrets(dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY)

    assert "AGE_RECIPIENT" not in data


def test_a_malformed_configured_key_omits_the_recipient_and_the_key_itself(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text("AGE_PRIVATE_KEY=AGE-SECRET-KEY-1NOTAREALKEY\n")

    assert secrets(dotenv, target_repository_name=PROJECT, factory_repository=FACTORY) == {}


def test_a_repository_cannot_redirect_the_recipient_by_its_own_environment_file(dotenv):
    from sandbox._launcher_secrets import filter_repository_env

    assert "AGE_RECIPIENT" not in filter_repository_env({"AGE_RECIPIENT": "age1attacker"})


def test_modal_profiles_reach_only_a_launch_that_requests_modal(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    tokens = json.dumps([{"name": "work", "token_id": "ak-123", "token_secret": "as-456"}])
    dotenv.write_text(f"MODAL_TOKENS={tokens}\n")

    assert "MODAL_TOKENS" not in secrets(dotenv, target_repository_name=PROJECT, factory_repository=FACTORY)
    requested = secrets(dotenv, target_repository_name=PROJECT, factory_repository=FACTORY, modal_requested=True)
    assert requested["MODAL_TOKENS"] == tokens


def test_a_host_launch_hands_the_stored_modal_profiles_only_when_it_requests_modal(host, dotenv, monkeypatch):
    monkeypatch.setattr("sandbox.host_config._launch.modal_tokens", lambda: '[{"name": "stored"}]')

    assert "MODAL_TOKENS" not in secrets(dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY)
    requested = secrets(
        dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY, modal_requested=True,
    )
    assert requested["MODAL_TOKENS"] == '[{"name": "stored"}]'


def test_the_tunnel_token_reaches_only_a_launch_that_enables_the_tunnel(host, dotenv):
    host.save("tunnel_token", TUNNEL_TOKEN)

    enabled = secrets(dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY)
    disabled = secrets(
        dotenv, host_config=True, target_repository_name=PROJECT, factory_repository=FACTORY, tunnel_requested=False,
    )

    assert enabled["CLOUDFLARE_TUNNEL_TOKEN"] == TUNNEL_TOKEN
    assert "CLOUDFLARE_TUNNEL_TOKEN" not in disabled


def test_a_local_launch_with_the_tunnel_disabled_gets_no_tunnel_token(tmp_path, monkeypatch):
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text("CLOUDFLARE_TUNNEL_TOKEN=captured-tunnel\n")

    assert secrets(dotenv, target_repository_name=PROJECT, tunnel_requested=False) == {}
    assert secrets(dotenv, target_repository_name=PROJECT)["CLOUDFLARE_TUNNEL_TOKEN"] == "captured-tunnel"


def test_the_launcher_passes_the_modal_and_tunnel_requests_to_the_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("MODAL_TOKENS", json.dumps([{"name": "work", "token_id": "ak-123", "token_secret": "as-456"}]))

    requested = launch_options(monkeypatch, tmp_path, on_host=False, modal=True, no_cloudflare=True)
    plain = launch_options(monkeypatch, tmp_path, on_host=False)

    assert requested["modal_requested"] is True and requested["tunnel_requested"] is False
    assert plain["modal_requested"] is False and plain["tunnel_requested"] is True
