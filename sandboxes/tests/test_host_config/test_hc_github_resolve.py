"""Readers of the runtime GitHub token and organization resolve the store on a Factory Host and the environment elsewhere."""

import pytest

from github_support import OTHER_TOKEN, TOKEN, FakeGitHub
from sandbox import env_store, host_config
from sandbox._launcher_secrets import build_sandbox_secrets
from sandbox.apps import LaunchCoordinator
from sandbox.apps._github_repos import CachedGitHubRepo
from sandbox.apps._store import set_default_store
from sandbox.config import default_org
from sandbox.host_config import _github_verify
from sandbox.scratchpad import resolve_config_repo_context


@pytest.fixture(autouse=True)
def no_github(monkeypatch):
    monkeypatch.setattr(_github_verify, "request_user", FakeGitHub())
    # A gh CLI login on the machine running the tests must never be consulted.
    monkeypatch.setattr(env_store.shutil, "which", lambda name: None)


@pytest.fixture
def host(config, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    set_default_store(config.store)
    yield config
    set_default_store(None)


def test_on_a_host_the_store_is_authoritative_and_the_environment_is_not_a_fallback(host, monkeypatch):
    host.save("gh_token", TOKEN)
    host.save("gh_org_name", "acme")
    monkeypatch.setenv("GH_TOKEN", OTHER_TOKEN)
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    assert env_store.resolve_gh_token() == TOKEN and env_store.resolve_gh_org() == "acme" and default_org() == "acme"
    assert env_store.resolve_gh_token("explicit") == "explicit" and env_store.resolve_gh_org("other") == "other"
    host.remove("gh_token")
    host.remove("gh_org_name")
    assert env_store.resolve_gh_token() is None and env_store.resolve_gh_org() is None and default_org() == ""


def test_off_the_host_the_environment_then_the_dotenv_is_read(config, monkeypatch):
    assert env_store.resolve_gh_token() is None and default_org() == ""
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    assert env_store.resolve_gh_token() == TOKEN and env_store.resolve_gh_org() == "acme" and default_org() == "acme"
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.delenv("GH_ORG_NAME")
    assert env_store.resolve_gh_token(extra={"GITHUB_TOKEN": OTHER_TOKEN}) == OTHER_TOKEN
    assert env_store.resolve_gh_org(extra={"GH_ORG": "from-dotenv"}) == "from-dotenv"


def test_a_host_imports_the_environment_on_first_use_then_follows_the_store(host, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    assert env_store.resolve_gh_token() == TOKEN
    host.remove("gh_token")
    assert env_store.resolve_gh_token() is None


def test_the_repository_catalog_uses_the_saved_token_and_organization(host, monkeypatch):
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    monkeypatch.setenv("GH_TOKEN", OTHER_TOKEN)
    host.save("gh_token", TOKEN)
    host.save("gh_org_name", "acme")
    asked = []

    def fetch(org, token):
        asked.append((org, token))
        return [CachedGitHubRepo(full_name="acme/app", name="app", owner="acme")]

    catalog = LaunchCoordinator(store=host.store, fetch_github_repos_fn=fetch).refresh_repo_catalog()
    assert asked == [("acme", TOKEN)] and catalog.org == "acme" and [r.full_name for r in catalog.repos] == ["acme/app"]


def test_the_repository_catalog_says_what_is_missing_and_where_to_add_it(host):
    coordinator = LaunchCoordinator(store=host.store, fetch_github_repos_fn=lambda org, token: [])
    with pytest.raises(ValueError, match="organization is not configured.*Factory Settings > Connections"):
        coordinator.refresh_repo_catalog()
    host.save("gh_org_name", "acme")
    with pytest.raises(ValueError, match="GitHub is not connected.*Factory Settings > Connections"):
        coordinator.refresh_repo_catalog()


def test_a_removed_token_is_not_replaced_by_the_process_environment_in_the_catalog(host, monkeypatch):
    host.save("gh_org_name", "acme")
    host.remove("gh_token")
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    with pytest.raises(ValueError, match="GitHub is not connected"):
        LaunchCoordinator(store=host.store, fetch_github_repos_fn=lambda org, token: []).refresh_repo_catalog()


def test_the_effective_environment_carries_the_saved_organization_and_no_stale_token(host):
    host.save("gh_org_name", "acme")
    env = LaunchCoordinator(store=host.store)._effective_env()
    assert env["GH_ORG_NAME"] == "acme" and "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env


def test_scratchpad_and_issues_resolve_the_saved_access_and_explain_a_gap(host, monkeypatch):
    host.remove("gh_org_name")  # the import-once decision is made: what the environment still holds is stale
    host.remove("gh_token")
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    monkeypatch.setenv("GITHUB_TOKEN", OTHER_TOKEN)
    with pytest.raises(ValueError, match="organization is not configured.*Factory Settings > Connections"):
        resolve_config_repo_context()
    host.save("gh_org_name", "acme")
    with pytest.raises(ValueError, match="GitHub is not connected.*Factory Settings > Connections"):
        resolve_config_repo_context()
    host.save("gh_token", TOKEN)
    assert resolve_config_repo_context() == ("acme", TOKEN)
    assert resolve_config_repo_context(org_name="other", gh_token="explicit") == ("other", "explicit")


def test_sandboxes_launched_from_a_host_receive_the_saved_token_and_organization(host, tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("GH_TOKEN=old-dotenv-token\nGH_ORG_NAME=old-dotenv-org\n")
    host.save("gh_token", TOKEN)
    host.save("gh_org_name", "acme")
    data = build_sandbox_secrets(dotenv, host_config=True).env
    assert (data["GH_TOKEN"], data["GH_ORG_NAME"]) == (TOKEN, "acme")
    host.remove("gh_token")
    host.remove("gh_org_name")
    data = build_sandbox_secrets(dotenv, host_config=True)
    assert not data.secrets or ("GH_TOKEN" not in data.env and "GH_ORG_NAME" not in data.env)


def test_local_cli_launches_keep_the_dotenv(host, tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("GH_TOKEN=old-dotenv-token\nGH_ORG_NAME=old-dotenv-org\n")
    host.save("gh_token", TOKEN)
    data = build_sandbox_secrets(dotenv).env
    assert (data["GH_TOKEN"], data["GH_ORG_NAME"]) == ("old-dotenv-token", "old-dotenv-org")


def test_the_overlay_leaves_the_environment_alone_off_the_host(config):
    env = {"GH_TOKEN": "keep", "GITHUB_TOKEN": "keep"}
    assert host_config.overlay_github(env) == {"GH_TOKEN": "keep", "GITHUB_TOKEN": "keep"}
