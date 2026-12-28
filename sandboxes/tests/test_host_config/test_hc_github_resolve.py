"""Runtime GitHub resolution uses the per-Factory GitHub Organization Connection and never leaks a PAT."""

import pytest

from sandbox import env_store, host_config
from sandbox._launcher_secrets import build_sandbox_secrets
from sandbox.apps import LaunchCoordinator
from sandbox.apps._github_repos import CachedGitHubRepo
from sandbox.config import default_org
from sandbox.host_config import _github
from sandbox.scratchpad import resolve_github_context

pytestmark = pytest.mark.slow_sandbox

TOKEN = "ghs_runtime_installation_token"
OTHER = "ghp_operator_environment_pat"


@pytest.fixture
def host(monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    monkeypatch.setattr(_github, "github_token", lambda: TOKEN)
    monkeypatch.setattr(_github, "github_org", lambda: "acme")
    monkeypatch.setattr(host_config, "github_token", lambda: TOKEN)
    monkeypatch.setattr(host_config, "github_org", lambda: "acme")
    monkeypatch.setattr(env_store.shutil, "which", lambda name: None)


def test_on_a_host_the_connection_is_authoritative_and_environment_pat_is_ignored(host, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", OTHER)
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    assert env_store.resolve_gh_token() == TOKEN
    assert env_store.resolve_gh_org() == "acme"
    assert default_org() == "acme"
    assert resolve_github_context() == ("acme", TOKEN)
    assert env_store.resolve_gh_token("explicit") == "explicit"
    assert env_store.resolve_gh_org("other") == "other"


def test_off_the_host_the_environment_then_the_dotenv_is_read(monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setattr(env_store.shutil, "which", lambda name: None)
    assert env_store.resolve_gh_token() is None and default_org() == ""
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    assert env_store.resolve_gh_token() == TOKEN and env_store.resolve_gh_org() == "acme" and default_org() == "acme"
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.delenv("GH_ORG_NAME")
    assert env_store.resolve_gh_token(extra={"GITHUB_TOKEN": OTHER}) == OTHER
    assert env_store.resolve_gh_org(extra={"GH_ORG": "from-dotenv"}) is None
    assert env_store.resolve_gh_org(extra={"GH_ORG_NAME": "from-dotenv"}) == "from-dotenv"


def test_the_retired_gh_org_environment_variable_is_ignored(monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setenv("GH_ORG", "legacy-org")
    monkeypatch.delenv("GH_ORG_NAME", raising=False)
    assert env_store.resolve_gh_org() is None
    assert default_org() == ""
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    assert env_store.resolve_gh_org() == "acme"


def test_factory_repository_identity_requires_gh_org_name(monkeypatch):
    from sandbox.provenance import factory_repository_identity

    monkeypatch.setenv("GH_ORG", "legacy-org")
    monkeypatch.delenv("GH_ORG_NAME", raising=False)
    assert factory_repository_identity() is None
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    assert factory_repository_identity() == "acme/software-factory"
    assert factory_repository_identity("explicit") == "explicit/software-factory"


def test_the_repository_catalog_uses_the_connection_token_and_organization(host, monkeypatch):
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    monkeypatch.setenv("GH_TOKEN", OTHER)
    asked = []

    def fetch(org, token):
        asked.append((org, token))
        return [CachedGitHubRepo(full_name="acme/app", name="app", owner="acme")]

    catalog = LaunchCoordinator(store=object.__new__(object) if False else _MemoryStore(), fetch_github_repos_fn=fetch).refresh_repo_catalog()
    assert asked == [("acme", TOKEN)] and catalog.org == "acme" and [r.full_name for r in catalog.repos] == ["acme/app"]


class _MemoryStore:
    def __init__(self):
        self.catalog = None

    def save_repo_catalog(self, catalog):
        self.catalog = catalog
        return catalog

    def get_repo_catalog(self):
        return self.catalog


def test_the_repository_catalog_says_what_is_missing_and_where_to_add_it(monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setattr(_github, "github_token", lambda: TOKEN)
    monkeypatch.setattr(_github, "github_org", lambda: "")
    monkeypatch.setattr(host_config, "github_token", lambda: TOKEN)
    monkeypatch.setattr(host_config, "github_org", lambda: "")
    coordinator = LaunchCoordinator(store=_MemoryStore(), fetch_github_repos_fn=lambda org, token: [])
    with pytest.raises(ValueError, match="organization is not configured.*Factory Settings > Connections"):
        coordinator.refresh_repo_catalog()
    monkeypatch.setattr(_github, "github_org", lambda: "acme")
    monkeypatch.setattr(host_config, "github_org", lambda: "acme")
    monkeypatch.setattr(_github, "github_token", lambda: None)
    monkeypatch.setattr(host_config, "github_token", lambda: None)
    with pytest.raises(ValueError, match="GitHub is not connected.*Factory Settings > Connections"):
        coordinator.refresh_repo_catalog()


def test_the_effective_environment_carries_the_organization_and_never_a_broad_token(host, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", OTHER)
    env = LaunchCoordinator(store=_MemoryStore())._effective_env()
    assert env["GH_ORG_NAME"] == "acme"
    assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env


def test_scratchpad_and_issues_resolve_the_connection_and_explain_a_gap(host, monkeypatch):
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    monkeypatch.setenv("GITHUB_TOKEN", OTHER)
    assert resolve_github_context() == ("acme", TOKEN)
    monkeypatch.setattr(_github, "github_org", lambda: "")
    monkeypatch.setattr(host_config, "github_org", lambda: "")
    with pytest.raises(ValueError, match="organization is not configured.*Factory Settings > Connections"):
        resolve_github_context()
    monkeypatch.setattr(_github, "github_org", lambda: "acme")
    monkeypatch.setattr(host_config, "github_org", lambda: "acme")
    monkeypatch.setattr(_github, "github_token", lambda: None)
    monkeypatch.setattr(host_config, "github_token", lambda: None)
    with pytest.raises(ValueError, match="GitHub is not connected.*Factory Settings > Connections"):
        resolve_github_context()


def test_sandboxes_launched_from_a_host_never_receive_a_broad_github_token_or_org(host, tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"GH_TOKEN={OTHER}\nGH_ORG_NAME=old-dotenv-org\nGH_ORG=legacy-org\nEXA_API_KEY=exa\n")
    data = build_sandbox_secrets(dotenv, host_config=True).env
    assert "GH_TOKEN" not in data and "GITHUB_TOKEN" not in data and "GH_ORG_NAME" not in data
    assert "GH_ORG" not in data


def test_local_cli_launches_also_do_not_receive_a_broad_github_token(host, tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"GH_TOKEN={OTHER}\nGH_ORG_NAME=old-dotenv-org\nGH_ORG=legacy-org\nEXA_API_KEY=exa\n")
    data = build_sandbox_secrets(dotenv).env
    assert "GH_TOKEN" not in data and "GH_ORG_NAME" not in data and "GH_ORG" not in data
    assert data["EXA_API_KEY"] == "exa"


def test_dotenv_factory_repository_scope_requires_gh_org_name(tmp_path, monkeypatch):
    from connection_support import AGE_KEY

    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"GH_ORG=legacy-org\nSOPS_AGE_KEY={AGE_KEY}\n")
    legacy = build_sandbox_secrets(dotenv, target_repository_name="legacy-org/software-factory").env
    assert "SOPS_AGE_KEY" not in legacy
    dotenv.write_text(f"GH_ORG_NAME=acme\nSOPS_AGE_KEY={AGE_KEY}\n")
    configured = build_sandbox_secrets(dotenv, target_repository_name="acme/software-factory").env
    assert configured["SOPS_AGE_KEY"] == AGE_KEY


def test_the_overlay_leaves_the_environment_alone_off_the_host(monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    env = {"GH_TOKEN": "keep", "GITHUB_TOKEN": "keep"}
    assert host_config.overlay_github(env) == {"GH_TOKEN": "keep", "GITHUB_TOKEN": "keep"}


def test_the_overlay_on_a_host_sets_only_the_organization_and_drops_stale_tokens(host):
    env = {"GH_TOKEN": OTHER, "GITHUB_TOKEN": OTHER, "GH_ORG_NAME": "stale"}
    overlay = host_config.overlay_github(env)
    assert overlay == {"GH_ORG_NAME": "acme"}
