"""Deployment adapter contracts tested without contacting Modal or SSHing to a real VPS."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from sandbox.dashboard_deploy import find_dashboard_source_dir
from sandbox.deployments._configuration import encode_configuration, write_snapshot
from sandbox.deployments._runtime import DeploymentRuntime
from sandbox.deployments._source import _git
from sandbox.host_key import HostKeyError

COMMIT = "a" * 40
OLD_COMMIT = "b" * 40


def test_explicit_checkout_cannot_fall_back_to_installed_dashboard(tmp_path):
    with pytest.raises(FileNotFoundError):
        find_dashboard_source_dir(tmp_path)
    source = tmp_path / "dashboard"
    source.mkdir()
    (source / "deploy.sh").touch()
    (source / "docker-compose.prod.yml").touch()
    assert find_dashboard_source_dir(tmp_path) == source


def test_git_timeout_never_includes_authentication_command():
    with patch("sandbox.deployments._source.subprocess.run", side_effect=subprocess.TimeoutExpired(["git", "secret-auth"], 180)):
        with pytest.raises(RuntimeError) as error:
            _git({"GH_TOKEN": "private-token", "GH_ORG_NAME": "example"}, ["ls-remote"])
    assert "secret-auth" not in str(error.value)
    assert "private-token" not in str(error.value)


def test_host_configuration_snapshot_uses_the_snapshot_store(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    values = {"GH_TOKEN": "token-value", "WEB_UI_PASSWORD": "password"}
    name = write_snapshot(values)
    from sandbox.deployments._configuration import load_snapshot

    assert name.startswith("factory-config-")
    assert load_snapshot(name)["GH_TOKEN"] == "token-value"


def test_previous_configuration_snapshots_vps_dotenv_and_fails_if_missing():
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {
        "RESOURCE_PLANE_SSH_HOST": "203.0.113.10",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
    }
    runtime.auth = ("old", "oldpass")
    runtime._run_ssh = Mock(
        return_value=subprocess.CompletedProcess(
            [], 0, "WEB_UI_USERNAME=vps-user\nWEB_UI_PASSWORD=vps-pass\nCUSTOM_KEY=val\n", ""
        )
    )
    loaded = runtime.previous_configuration()
    assert loaded == {"WEB_UI_USERNAME": "vps-user", "WEB_UI_PASSWORD": "vps-pass", "CUSTOM_KEY": "val"}
    assert runtime.auth == ("vps-user", "vps-pass")
    assert "/opt/sandbox-dashboard/.env" in runtime._run_ssh.call_args.args[1]

    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    with pytest.raises(RuntimeError, match="Bootstrap Factory Dashboard"):
        runtime.previous_configuration()


def test_maintenance_http_calls_hit_factory_host_internal_endpoints():
    runtime = object.__new__(DeploymentRuntime)
    runtime.origin = "https://apps.example.com"
    runtime.auth = ("admin", "secret")
    with (
        patch("sandbox.deployments._runtime.httpx.post") as mock_post,
        patch("sandbox.deployments._runtime.httpx.get") as mock_get,
    ):
        mock_post.return_value = Mock(raise_for_status=Mock(), json=lambda: {"owner": "d1", "active": {"t1": "Launch"}})
        mock_get.return_value = Mock(raise_for_status=Mock(), json=lambda: {"owner": "d1", "active": {}})
        active = runtime.close_maintenance("d1")
        assert active == {"t1": "Launch"}
        assert mock_post.call_args.args[0] == "https://apps.example.com/api/internal/maintenance/close"
        assert runtime.maintenance_status()["owner"] == "d1"
        assert mock_get.call_args.args[0] == "https://apps.example.com/api/internal/maintenance/status"
        runtime.open_maintenance("d1")
        assert mock_post.call_args_list[1].args[0] == "https://apps.example.com/api/internal/maintenance/open"


def test_deploy_backend_and_stop_backend_preserve_data_and_use_ghcr_sha(tmp_path):
    checkout_dir = tmp_path / "release"
    (checkout_dir / "dashboard").mkdir(parents=True)
    (checkout_dir / "dashboard" / "deploy.sh").touch()
    (checkout_dir / "dashboard" / "docker-compose.prod.yml").touch()

    runtime = object.__new__(DeploymentRuntime)
    runtime.domain = "apps.example.com"
    runtime.log = lambda _msg: None
    runtime.values = {
        "GH_TOKEN": "ghp_tok",
        "GH_ORG_NAME": "YoungMahesh",
        "WEB_UI_USERNAME": "admin",
        "WEB_UI_PASSWORD": "secret",
        "RESOURCE_PLANE_SSH_HOST": "203.0.113.10",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
    }
    runtime._previous_values = {**runtime.values, "CUSTOM_OLD": "kept"}
    runtime._image_vars = {
        COMMIT: {
            "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{COMMIT}",
            "DASHBOARD_WEB_IMAGE": f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{COMMIT}",
            "FACTORY_AUTOMATION_WORKER_IMAGE": f"ghcr.io/youngmahesh/software-factory-automation-worker:sha-{COMMIT}",
            "FACTORY_AUTOMATION_BASE_IMAGE": f"ghcr.io/youngmahesh/software-factory-automation-runtime:sha-{COMMIT}",
        }
    }
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))

    runtime.stop_backend()
    assert "stop factory-backend" in runtime._run_ssh.call_args.args[1]
    assert "stop automation-worker" in runtime._run_ssh.call_args.args[1]

    old_secret = f"factory-config-{encode_configuration(runtime._previous_values)['FACTORY_CONFIG_ID'][:40]}"
    with (
        patch("sandbox.deployments._runtime.read_full_head_commit", return_value=COMMIT),
        patch("sandbox.deployments._runtime.sync_dashboard_to_vps", return_value=True),
        patch("sandbox.deployments._runtime._write_remote_b64", return_value=(True, "ok")) as write_env,
    ):
        runtime.deploy_backend(checkout_dir, old_secret)

    assert write_env.call_args.args[1] == "/opt/sandbox-dashboard/.env"
    assert f"FACTORY_BACKEND_IMAGE=ghcr.io/youngmahesh/software-factory-factory-backend:sha-{COMMIT}" in write_env.call_args.args[2]
    assert "SOFTWARE_FACTORY_COMMIT=" + COMMIT in write_env.call_args.args[2]
    assert f"NEXT_PUBLIC_DASHBOARD_COMMIT={COMMIT}" in write_env.call_args.args[2]
    assert "pull factory-backend" in runtime._run_ssh.call_args.args[1]
    assert f"docker pull \"${{FACTORY_AUTOMATION_BASE_IMAGE" in runtime._run_ssh.call_args.args[1]
    assert "software-factory-automation-runtime:sha-" + COMMIT in write_env.call_args.args[2]
    assert "pull factory-backend automation-worker" in runtime._run_ssh.call_args.args[1]
    assert "up -d --no-deps factory-backend automation-worker" in runtime._run_ssh.call_args.args[1]


def test_deploy_backend_restores_previous_config_snapshot_and_verifies_commit(tmp_path, monkeypatch):
    checkout_dir = tmp_path / "release"
    (checkout_dir / "dashboard").mkdir(parents=True)
    (checkout_dir / "dashboard" / "deploy.sh").touch()
    (checkout_dir / "dashboard" / "docker-compose.prod.yml").touch()

    prev_values = {
        "GH_TOKEN": "ghp_old",
        "GH_ORG_NAME": "YoungMahesh",
        "WEB_UI_USERNAME": "old_user",
        "WEB_UI_PASSWORD": "old_password",
        "RESOURCE_PLANE_SSH_HOST": "203.0.113.10",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "DEFAULT_TIMEZONE": "UTC",
    }
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    prev_secret = write_snapshot(prev_values)

    runtime = object.__new__(DeploymentRuntime)
    runtime.domain = "apps.example.com"
    runtime.log = lambda _msg: None
    runtime.values = {**prev_values, "WEB_UI_USERNAME": "new_user", "DEFAULT_TIMEZONE": "Asia/Kolkata"}
    runtime._previous_values = None
    runtime._image_vars = {
        OLD_COMMIT: {
            "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{OLD_COMMIT}",
            "DASHBOARD_WEB_IMAGE": f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{OLD_COMMIT}",
        }
    }

    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    with (
        patch("sandbox.deployments._runtime.read_full_head_commit", return_value=OLD_COMMIT),
        patch("sandbox.deployments._runtime.sync_dashboard_to_vps", return_value=True),
        patch("sandbox.deployments._runtime._write_remote_b64", return_value=(True, "ok")) as write_env,
    ):
        runtime.deploy_backend(checkout_dir, prev_secret)

    assert "WEB_UI_USERNAME=old_user" in write_env.call_args.args[2]
    assert "DEFAULT_TIMEZONE=" not in write_env.call_args.args[2]

    # deploy_dashboard writes full 40-char commit so /api/health matches verification check
    with (
        patch("sandbox.deployments._runtime.deploy_dashboard", return_value=0) as mock_dash,
        patch(
            "sandbox.deployments._runtime.httpx.get",
            return_value=Mock(raise_for_status=Mock(), json=lambda: {"dashboard_commit": OLD_COMMIT}),
        ),
    ):
        origin = runtime.deploy_dashboard(checkout_dir, OLD_COMMIT)
    assert origin == "https://apps.example.com"
    assert mock_dash.call_args.kwargs["dashboard_commit"] == OLD_COMMIT


def test_dashboard_retry_refuses_configuration_drift():
    runtime = object.__new__(DeploymentRuntime)
    runtime.previous_configuration = lambda: {"CUSTOM_SETTING": "new-value"}
    with pytest.raises(RuntimeError, match="configuration changed"):
        runtime.use_verified_configuration("factory-config-stale")


def test_selected_backend_definition_can_be_validated_without_a_cloud_deployment():
    from pathlib import Path

    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {}
    runtime.log = lambda message: None
    runtime.preflight_backend(Path(__file__).resolve().parents[2])


def test_run_ssh_translates_a_changed_host_key_instead_of_returning_stderr():
    runtime = object.__new__(DeploymentRuntime)
    cfg = SimpleNamespace(host="factory-host.test", port=2222)
    refused = subprocess.CompletedProcess([], 255, stdout="", stderr="WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\n")
    with (
        patch("sandbox.deployments._runtime.build_ssh_cmd", return_value=["ssh"]),
        patch("sandbox.deployments._runtime.subprocess.run", return_value=refused),
    ):
        with pytest.raises(HostKeyError, match="modal-sandbox host pin"):
            runtime._run_ssh(cfg, "true")
