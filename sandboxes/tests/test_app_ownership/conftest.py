"""Deploy real app workflows using the local SSH and Docker test adapters."""

import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from sandboxes.tests.test_host_ingress.conftest import ingress
from sandbox.app_deploy import _caddy, _deploy
from sandbox.app_deploy._compose import HOST_OVERLAY, HOST_OVERLAY_NAME
from sandbox.app_deploy._config import AppDeployRequest, resolve_deploy_target


@pytest.fixture
def apps(ingress, monkeypatch):
    factory = ingress.tmp_path / "factory"
    factory.mkdir()
    key = factory / "key"
    key.write_text("unused test key")
    key.chmod(0o600)
    (factory / ".env").write_text(
        f"FACTORY_HOST_SSH_HOST=unused.invalid\nFACTORY_HOST_SSH_KEY={key}\n"
        "APPS_BASE_DOMAIN=apps.example.com\nGH_ORG_NAME=test-org\nGH_TOKEN=unused-test-token\n"
    )
    remote_base = ingress.tmp_path / "hosted"
    remote_base.mkdir()
    registry = ingress.root / ".factory-apps"
    (ingress.root / "conf/sites/apps-wildcard.caddy").write_text("*.apps.example.com {}")
    monkeypatch.setattr("sandbox.app_deploy._ownership.REGISTRY_DIR", str(registry))
    monkeypatch.setattr("sandbox.app_deploy._ownership.APPS_DIR", str(ingress.root / "conf/apps"))
    for module in ("sandbox.app_deploy._ownership", "sandbox.app_deploy._deploy"):
        monkeypatch.setattr(f"{module}.build_ssh_cmd", lambda _config, command: ["bash", "-c", command])
    monkeypatch.setattr(_deploy, "check_ssh_connection", lambda _config: True)
    monkeypatch.setattr(_deploy, "check_remote_docker", lambda _config: (True, "Docker available"))
    monkeypatch.setattr(_deploy, "stage_remote_ca_cert", lambda *args, **kwargs: False)
    monkeypatch.setattr(_deploy, "resolve_sandbox_bundle", lambda *args, **kwargs: None)
    monkeypatch.setattr(_deploy, "read_staging_values", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        _deploy, "resolve_hosted_image",
        lambda owner, repo, branch, token, **_kwargs: (f"ghcr.io/{owner.lower()}/{repo.lower()}:{'a' * 40}", "a" * 40),
    )

    def sync_github(_config, _owner, repo, _branch, remote_dir, _token, **_kwargs):
        source = next(
            path for path in (ingress.tmp_path / "local").iterdir()
            if path.name.lower() == repo.lower()
        )
        shutil.copytree(
            source, remote_dir, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".env", ".git"),
        )

    monkeypatch.setattr(_deploy, "sync_github_app_on_vps", sync_github)
    read_remote = _deploy._read_remote

    def read(config, path, *args, **kwargs):
        if path.startswith("/opt/caddy/"):
            path = path.replace("/opt/caddy/", f"{ingress.root}/", 1)
        return read_remote(config, path, *args, **kwargs)

    monkeypatch.setattr(_deploy, "_read_remote", read)
    monkeypatch.setattr(
        _deploy, "ensure_app_caddy_route",
        lambda *args, **kwargs: _caddy.ensure_app_caddy_route(*args, caddy_dir=str(ingress.root), **kwargs),
    )
    monkeypatch.setattr(
        _deploy, "remove_app_caddy_route",
        lambda *args, **kwargs: _caddy.remove_app_caddy_route(*args, caddy_dir=str(ingress.root), **kwargs),
    )
    for env_key in (
        "FACTORY_HOST_SSH_HOST",
        "FACTORY_HOST_SSH_USER",
        "FACTORY_HOST_SSH_PORT",
        "FACTORY_HOST_SSH_KEY",
        "RESOURCE_PLANE_SSH_HOST",
        "RESOURCE_PLANE_SSH_USER",
        "RESOURCE_PLANE_SSH_PORT",
        "RESOURCE_PLANE_SSH_KEY",
        "RESOURCE_PLANE_REMOTE_DIR",
        "RESOURCE_PLANE_DOMAIN",
        "APPS_BASE_DOMAIN",
        "CLOUDFLARE_DNS_API_TOKEN",
        "CLOUDFLARE_API_TOKEN",
    ):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setenv("GH_ORG_NAME", "test-org")
    monkeypatch.setenv("GH_TOKEN", "unused-test-token")

    def project(name):
        directory = ingress.tmp_path / "local" / name
        directory.mkdir(parents=True)
        (directory / "package.json").write_text(json.dumps({"name": name}))
        (directory / "Dockerfile").write_text("FROM scratch\n")
        (directory / "docker-compose.yml").write_text("services:\n  web:\n    image: test\n")
        (directory / ".env").write_text("NODE_ENV=development\nBETTER_AUTH_SECRET=test\n")
        return directory

    def request(directory=None, **kwargs):
        repo = kwargs.pop("repo", f"test-org/{directory.name}" if directory else None)
        return AppDeployRequest(
            repo=repo, remote_base_dir=str(remote_base), **kwargs,
        )

    def seed(local, *, owner="test-org"):
        """Writes the host state a completed deployment of `local` leaves behind, without deploying.

        A deploy costs about a second of SSH and Docker adapter calls, and these tests need an app
        that already exists, not the deploy that built it. The files, registry record, route
        receipt and container labels use the formats the deploy writes; the operation under test
        still runs through the real code.
        """
        target = resolve_deploy_target(repo=f"{owner}/{local.name}")
        remote = Path(target.remote_directory(str(remote_base)))
        remote.mkdir(parents=True, exist_ok=True)
        (remote / "docker-compose.yml").write_text((local / "docker-compose.yml").read_text())
        (remote / ".env").write_text("NODE_ENV=production\n")
        (remote / HOST_OVERLAY_NAME).write_text(HOST_OVERLAY)
        record = {
            "version": 1, "repo_name": target.bare_repo, "owner": target.org_name,
            "app_slug": target.app_slug, "remote_dir": str(remote),
            "container_name": f"{target.app_slug}-web",
        }
        registry.mkdir(parents=True, exist_ok=True)
        (registry / f"{target.app_slug}.json").write_text(json.dumps(record))
        (ingress.root / "conf/apps").mkdir(parents=True, exist_ok=True)
        (ingress.root / "conf/apps" / f"{target.app_slug}.caddy").write_text(_caddy.render_app_route(
            target.app_slug, f"{target.app_slug}.apps.example.com", f"{target.app_slug}-web:3000", ownership=record,
        ))
        apps_state = ingress.state().get("apps", {})
        apps_state[f"{target.app_slug}-web"] = {
            "labels": {
                "com.docker.compose.project": target.app_slug,
                "com.docker.compose.project.working_dir": str(remote),
            },
            "running": True,
        }
        ingress.state(apps=apps_state)
        return remote

    return SimpleNamespace(
        ingress=ingress, factory=factory, remote_base=remote_base,
        registry=registry, project=project, request=request, seed=seed,
    )
