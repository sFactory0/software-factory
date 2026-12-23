from __future__ import annotations

from io import StringIO
from types import SimpleNamespace
import subprocess

import pytest

from dotenv import dotenv_values
from sandbox import host_ssh
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.deployments._ghcr import build_stack_images
from sandbox.deployment_cli._cli import _parser, _run, main
from sandbox.bootstrap_config import deployment_values
from sandbox.deployment_cli._infra import _render_host_env, _require_github_org
from sandbox.config import parse_env_file, resolve_staging_web_ui_credentials
from sandbox.host_key import HostKeyNotPinned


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


@pytest.mark.parametrize("names", [
    {"FACTORY_HOST_SSH_HOST": "factory.example", "FACTORY_HOST_SSH_PORT": "2222"},
    {"RESOURCE_PLANE_SSH_HOST": "factory.example", "RESOURCE_PLANE_SSH_PORT": "2222"},
])
def test_refresh_config_includes_the_resolved_host_pin_in_snapshot_input(monkeypatch, tmp_path, names):
    source = tmp_path / "factory.env"
    source.write_text(serialize_dotenv(names))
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
    assert uploaded[host_ssh.HOST] == "factory.example"
    assert uploaded[host_ssh.PORT] == "2222"
    assert "RESOURCE_PLANE_SSH_HOST" not in uploaded and "RESOURCE_PLANE_SSH_PORT" not in uploaded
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


def test_host_environment_allows_consumer_deployments_without_github_organization() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    credentials = {"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret"}
    rendered = parse_env_file(_render_host_env(credentials, images, {}))
    assert "GH_ORG_NAME" not in rendered
    assert rendered["DEPLOYMENT_BACKEND_API_IMAGE"].endswith("sha-" + "a" * 40)
    with pytest.raises(ValueError, match="GH_ORG_NAME"):
        _render_host_env(credentials, images, {"GH_ORG_NAME": "replace-with-github-organization"})
    official = parse_env_file(
        _render_host_env(credentials, images, {"FACTORY_DEPLOYMENT_CHANNEL": "official-release"})
    )
    assert official["FACTORY_DEPLOYMENT_CHANNEL"] == "official-release"


def test_host_environment_carries_the_staging_pair_only_when_it_is_provided() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    shared = {"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret"}
    staged = {**shared, "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "preview-secret"}
    rendered = parse_env_file(_render_host_env(staged, images, {"GH_ORG_NAME": "acme"}))
    assert rendered["STAGING_WEB_UI_USERNAME"] == "factory-preview"
    assert rendered["STAGING_WEB_UI_PASSWORD"] == "preview-secret"
    assert "STAGING_WEB_UI_" not in _render_host_env(shared, images, {"GH_ORG_NAME": "acme"})
    dollar = _render_host_env({**shared, "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "pre$view"},
                              images, {"GH_ORG_NAME": "acme"})
    assert 'STAGING_WEB_UI_PASSWORD="pre$$view"' in dollar
    with pytest.raises(ValueError, match="together"):
        _render_host_env({**shared, "STAGING_WEB_UI_USERNAME": "factory-preview"}, images, {"GH_ORG_NAME": "acme"})


def test_the_configuration_snapshot_keeps_the_staging_pair_from_the_rendered_environment() -> None:
    images = build_stack_images("deployment-backend", "a" * 40, owner="YoungMahesh", repo="software-factory")
    credentials = {
        "WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret",
        "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "preview-secret",
    }
    # The Deployment Backend's previous_configuration() reads this rendered file back, so the pair must survive it.
    snapshot = deployment_values(parse_env_file(_render_host_env(credentials, images, {"GH_ORG_NAME": "acme"})))
    assert snapshot["STAGING_WEB_UI_USERNAME"] == "factory-preview"
    assert snapshot["STAGING_WEB_UI_PASSWORD"] == "preview-secret"


@pytest.mark.parametrize("env", [
    {"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret"},
    {"WEB_UI_USERNAME": "factory", "WEB_UI_PASSWORD": "strong secret", "STAGING_WEB_UI_USERNAME": ""},
])
def test_the_staging_pair_is_absent_unless_the_environment_sets_both_names(env) -> None:
    assert resolve_staging_web_ui_credentials(env) == {}


def test_a_half_staging_pair_is_refused_so_no_snapshot_or_host_file_takes_one_name() -> None:
    with pytest.raises(ValueError, match="together"):
        resolve_staging_web_ui_credentials({"STAGING_WEB_UI_PASSWORD": "preview-secret"})


@pytest.mark.parametrize("env", [{}, {"GH_ORG_NAME": "  "}, {"GH_ORG_NAME": "bad org"}])
def test_install_stops_before_touching_the_host_without_a_valid_organization(env) -> None:
    with pytest.raises(ValueError, match="GH_ORG_NAME"):
        _require_github_org(env)


def test_valid_organization_is_passed_through_trimmed() -> None:
    assert _require_github_org({"GH_ORG_NAME": " sFactory0 "}) == {"GH_ORG_NAME": "sFactory0"}


def _prepare_ssh_key(tmp_path, monkeypatch):
    key = tmp_path / "vps_key"
    key.write_text("not-a-real-key\n")
    key.chmod(0o600)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_HOST", "0")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_REMOTE_LOCK", "")
    return key


def test_remote_deployment_cli_uses_pinned_strict_ssh(monkeypatch, tmp_path, pinned_factory_host):
    key = _prepare_ssh_key(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert main(["--host", "factory.example", "--port", "2222", "--key", str(key), "status"]) == 0
    assert len(seen) == 1
    cmd = seen[0]
    assert cmd[:5] == ["ssh", "-p", "2222", "-i", str(key)]
    assert "StrictHostKeyChecking=yes" in cmd
    assert f"UserKnownHostsFile={pinned_factory_host}" in cmd
    assert "GlobalKnownHostsFile=/dev/null" in cmd


def test_remote_deployment_cli_stops_before_ssh_when_host_key_is_unpinned(monkeypatch, tmp_path, capsys):
    key = _prepare_ssh_key(tmp_path, monkeypatch)
    monkeypatch.setattr("sandbox.host_key.ensure_known_hosts", lambda cfg: (_ for _ in ()).throw(HostKeyNotPinned(cfg.host, cfg.port, [])))
    called = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: called.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert main(["--host", "factory.example", "--key", str(key), "status"]) == 1
    assert called == []
    assert "modal-sandbox host pin" in capsys.readouterr().err


def test_remote_backup_reports_host_key_mismatch_clearly(monkeypatch, tmp_path, capsys):
    key = _prepare_ssh_key(tmp_path, monkeypatch)
    archive = tmp_path / "backup.tar.age"
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(
            cmd, 255, stdout=b"", stderr=b"WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nHost key verification failed.\n"
        ),
    )
    assert main(["--host", "factory.example", "--key", str(key), "backup", str(archive), "--recipient", "age1example"]) == 1
    assert not archive.exists()
    assert "host key" in capsys.readouterr().err.lower()
