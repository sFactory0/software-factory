"""Scaffolding, deployment and GitHub source mode use consistent app identity."""

from dataclasses import replace
import json
import shutil

import pytest

from sandbox.app_deploy import _deploy, deploy_app
from sandbox.app_deploy._cli import main as deploy_app_main
from sandbox.app_deploy._config import resolve_deploy_target
from sandbox.env_store import VaultBundle
from scripts.create_app import main as create_app_main

pytestmark = pytest.mark.slow_sandbox


def test_create_app_and_deploy_app_work_without_github_owner(apps, monkeypatch):
    dotenv = apps.factory / ".env"
    dotenv.write_text("\n".join(
        line for line in dotenv.read_text().splitlines() if not line.startswith(("GH_ORG_NAME=", "GH_TOKEN="))
    ) + "\n")
    monkeypatch.delenv("GH_ORG_NAME")
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr("sandbox.app_scaffolder._cloud.resolve_factory_root", lambda: apps.factory)
    monkeypatch.setattr(_deploy, "resolve_factory_root", lambda: apps.factory)

    def deploy(request, **kwargs):
        return deploy_app(
            replace(request, remote_base_dir=str(apps.remote_base)), **kwargs,
        )

    monkeypatch.setattr("sandbox.app_deploy.deploy_app", deploy)
    monkeypatch.setattr("sandbox.app_deploy._cli.deploy_app", deploy)
    directory = apps.ingress.tmp_path / "my-app"
    assert create_app_main([
        str(directory), "--deploy", "--no-install", "--no-git", "--no-skills",
        "--no-db", "--no-auth", "--skip-migrate",
    ]) == 1
    with pytest.raises(SystemExit) as refused:
        deploy_app_main([str(directory)])
    assert refused.value.code == 2
    assert not (apps.registry / "my-app.json").exists()


def test_github_mode_pulls_vault_and_owns_the_deployed_repository(apps, monkeypatch):
    source = apps.project("demo")
    monkeypatch.setattr(_deploy, "resolve_sandbox_bundle", lambda *args, **kwargs: VaultBundle(
        env_dict={"BETTER_AUTH_SECRET": "vault-value", "FROM_DEFAULT": "kept"}))
    # Staging Credentials are read on top of the default environment (ADR 0136).
    monkeypatch.setattr(_deploy, "read_staging_values", lambda owner, token, repo: {
        "BETTER_AUTH_SECRET": "staging-value", "STAGING_ONLY": "present"})

    def sync(_config, owner, name, branch, remote_dir, token, **_kwargs):
        assert (owner, name, branch) == ("test-org", "demo", "main")
        shutil.copytree(source, remote_dir, ignore=shutil.ignore_patterns(".env"))

    monkeypatch.setattr(_deploy, "sync_github_app_on_vps", sync)
    result = deploy_app(apps.request(repo="test-org/demo"), repo_root=apps.factory)
    assert result.source_mode == "github"
    deployed_env = (apps.remote_base / "demo/.env").read_text()
    assert "BETTER_AUTH_SECRET=staging-value" in deployed_env and "vault-value" not in deployed_env
    assert "FROM_DEFAULT=kept" in deployed_env and "STAGING_ONLY=present" in deployed_env
    assert json.loads((apps.registry / "demo.json").read_text())["owner"] == "test-org"


@pytest.mark.parametrize("repo", ["../demo", "owner/../demo", "owner/name/extra", "owner/name'"])
def test_invalid_app_names_are_rejected_before_host_operations(tmp_path, repo):
    with pytest.raises(ValueError, match="Invalid Hosted App"):
        resolve_deploy_target(repo=repo, cwd=tmp_path)
