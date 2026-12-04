from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
import subprocess

import pytest

from dotenv import dotenv_values
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.deployments._ghcr import build_stack_images
from sandbox.deployment_cli._cli import _parser, _run
from sandbox.deployment_cli._infra import _render_host_env, _require_github_org
from sandbox.config import parse_env_file


def test_deployment_backend_stack_uses_pinned_api_and_worker_images() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    assert images == {
        "DEPLOYMENT_BACKEND_API_IMAGE": "ghcr.io/youngmahesh/software-factory-deployment-backend-api:sha-" + "a" * 40,
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": "ghcr.io/youngmahesh/software-factory-deployment-backend-worker:sha-" + "a" * 40,
    }


def test_operator_cli_accepts_local_dir_and_backup_archive() -> None:
    args = _parser().parse_args(["--local-dir", "/tmp/deployment", "backup", "/tmp/backup.tar.age", "--recipient", "age1example"])
    assert args.command == "backup"
    assert str(args.local_dir) == "/tmp/deployment"
    assert str(args.archive) == "/tmp/backup.tar.age"


def test_refresh_config_includes_the_resolved_host_pin_in_snapshot_input(monkeypatch, tmp_path):
    source = tmp_path / "factory.env"
    source.write_text(serialize_dotenv({"RESOURCE_PLANE_SSH_HOST": "factory.example",
                                        "RESOURCE_PLANE_SSH_PORT": "2222"}))
    pin = "factory.example ssh-ed25519 public-key-line\n"
    monkeypatch.setattr("sandbox.host_key.pin_for_snapshot", lambda cfg: pin if (cfg.host, cfg.port) == ("factory.example", 2222) else "")
    captured = {}

    def run(command, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", run)
    args = SimpleNamespace(local_dir=tmp_path, command="refresh-config", env_file=source)
    assert _run(args, str(tmp_path)) == 0
    uploaded = dotenv_values(stream=StringIO(captured["input"].decode()))
    assert uploaded["FACTORY_HOST_KNOWN_HOSTS"] == pin


def test_recovery_cli_requires_verified_outcome() -> None:
    args = _parser().parse_args(["recover", "docs", "docs-123", "--outcome", "published"])
    assert (args.kind, args.job_id, args.outcome) == ("docs", "docs-123", "published")


def test_bootstrap_environment_contains_real_shared_auth_and_pinned_images() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    raw = _render_host_env({"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret"}, images, {"GH_ORG_NAME": "acme"})
    values = parse_env_file(raw)
    assert values["WEB_UI_PASSWORD"] == "strong secret"
    assert values["GH_ORG_NAME"] == "acme"
    assert values["DEPLOYMENT_BACKEND_API_IMAGE"].endswith("sha-" + "a" * 40)
    assert "replace-with" not in raw
    dollar_env = _render_host_env({"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "a$b"}, images, {"GH_ORG_NAME": "acme"})
    assert 'WEB_UI_PASSWORD="a$$b"' in dollar_env


def test_host_environment_requires_github_organization_for_commit_lookups() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    credentials = {"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret"}
    with pytest.raises(ValueError, match="GH_ORG_NAME"):
        _render_host_env(credentials, images, {})
    with pytest.raises(ValueError, match="GH_ORG_NAME"):
        _render_host_env(credentials, images, {"GH_ORG_NAME": "replace-with-github-organization"})


@pytest.mark.parametrize("env", [{}, {"GH_ORG_NAME": "  "}, {"GH_ORG_NAME": "bad org"}])
def test_install_stops_before_touching_the_host_without_a_valid_organization(env) -> None:
    with pytest.raises(ValueError, match="GH_ORG_NAME"):
        _require_github_org(env)


def test_valid_organization_is_passed_through_trimmed() -> None:
    assert _require_github_org({"GH_ORG_NAME": " sFactory0 "}) == {"GH_ORG_NAME": "sFactory0"}
