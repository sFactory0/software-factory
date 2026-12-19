"""Deployment adapter contracts tested without contacting Modal or SSHing to a real VPS."""

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from sandbox.dashboard_deploy import find_dashboard_source_dir
from sandbox.deployments._configuration import encode_configuration, write_snapshot
from sandbox.deployments._host_storage import (
    MIN_FREE_BYTES,
    factory_image_cleanup_script,
    keep_image_refs,
    parse_cleanup_output,
)
from sandbox.deployments._runtime import DeploymentRuntime
from sandbox.deployments._source import _git
from sandbox.host_key import HostKeyError

pytestmark = pytest.mark.slow_sandbox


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
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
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


def test_factory_image_cleanup_removes_only_unused_sha_tags_and_keeps_targets(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    removed = tmp_path / "removed"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:2] == ['ps', '-aq']:\n"
        " print('live'); print('staging'); sys.exit(0)\n"
        "if args[:2] == ['inspect', '--format']:\n"
        " print('sha256:live' if args[-1] == 'live' else 'sha256:staging'); sys.exit(0)\n"
        "if args[:3] == ['image', 'ls', '--no-trunc']:\n"
        " for line in [\n"
        "   'ghcr.io/acme/software-factory-factory-backend:sha-old sha256:old',\n"
        "   'ghcr.io/acme/software-factory-factory-backend:sha-target sha256:target',\n"
        "   'ghcr.io/acme/software-factory-factory-backend:sha-live sha256:live',\n"
        "   'ghcr.io/acme/software-factory-dashboard-web:latest sha256:latest',\n"
        "   'ghcr.io/acme/software-factory-automation-worker:local sha256:staging',\n"
        "   'ghcr.io/acme/software-factory-testing-runner:sha-old sha256:testing',\n"
        "   'ghcr.io/acme/software-factory-automation-worker:sha-cannot-remove sha256:cannot',\n"
        "   'ghcr.io/acme/software-factory-deployment-backend-api:sha-other sha256:other',\n"
        "   'ghcr.io/acme/unrelated-app:sha-other sha256:unrelated',\n"
        " ]: print(line)\n"
        " sys.exit(0)\n"
        "if args[:2] == ['image', 'rm']:\n"
        " open(os.environ['REMOVED_IMAGES'], 'a').write(args[2] + '\\n')\n"
        " sys.exit(1 if args[2].endswith('cannot-remove') else 0)\n"
        "if args[:2] == ['image', 'prune']:\n"
        " sys.exit(0)\n"
        "if args[:1] == ['info']:\n"
        " print('/'); sys.exit(0)\n"
        "sys.exit(2)\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    target = "ghcr.io/acme/software-factory-factory-backend:sha-target"
    script = factory_image_cleanup_script([target])
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "REMOVED_IMAGES": str(removed)}
    result = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True, check=False)

    assert result.returncode == 0
    assert set(removed.read_text(encoding="utf-8").splitlines()) == {
        "ghcr.io/acme/software-factory-factory-backend:sha-old",
        "ghcr.io/acme/software-factory-testing-runner:sha-old",
        "ghcr.io/acme/software-factory-automation-worker:sha-cannot-remove",
    }
    assert parse_cleanup_output(result.stdout)[0] == 2
    free_bytes = parse_cleanup_output(result.stdout)[1]
    assert free_bytes is not None and free_bytes > 0


def test_keep_image_refs_includes_the_target_and_the_deployed_automation_runtime():
    refs = keep_image_refs(
        COMMIT,
        {"GH_ORG_NAME": "Acme", "GHCR_REPO": "software-factory"},
        {"FACTORY_AUTOMATION_BASE_IMAGE": "ghcr.io/acme/software-factory-automation-runtime:sha-old"},
    )

    assert f"ghcr.io/acme/software-factory-factory-backend:sha-{COMMIT}" in refs
    assert "ghcr.io/acme/software-factory-automation-runtime:sha-old" in refs
    assert not any("t3-host" in ref for ref in refs)


def test_require_free_space_refuses_a_pull_below_the_minimum():
    runtime = object.__new__(DeploymentRuntime)
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess(
        [], 0, f"FREE_BYTES={MIN_FREE_BYTES - 1}\n", ""
    ))

    with pytest.raises(RuntimeError, match="free before image pulls"):
        runtime.require_free_space()


def test_require_free_space_logs_the_available_space():
    runtime = object.__new__(DeploymentRuntime)
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess(
        [], 0, f"FREE_BYTES={MIN_FREE_BYTES + 1024**3}\n", ""
    ))

    runtime.require_free_space()

    script = runtime._run_ssh.call_args.args[1]
    assert "FREE_BYTES=" in script
    assert "docker image rm" not in script
    runtime.log.assert_called_once_with("✓ Factory Host has 9.0 GiB free before image pulls.")


def test_reclaim_host_storage_logs_reclaimed_tags_and_checks_free_space():
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {"GH_ORG_NAME": "Acme", "GHCR_REPO": "software-factory"}
    runtime._previous_values = {
        "FACTORY_AUTOMATION_BASE_IMAGE": "ghcr.io/acme/software-factory-automation-runtime:sha-old",
    }
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess(
        [], 0, f"REMOVED=7\nFREE_BYTES={MIN_FREE_BYTES + 1}\n", ""
    ))

    runtime.reclaim_host_storage(COMMIT)

    script = runtime._run_ssh.call_args.args[1]
    assert "docker image rm" in script
    assert f"ghcr.io/acme/software-factory-factory-backend:sha-{COMMIT}" in script
    assert "ghcr.io/acme/software-factory-automation-runtime:sha-old" in script
    runtime.log.assert_any_call("✓ Removed 7 unused Factory stack image tag(s) from the Factory Host.")


def test_reclaim_host_storage_refuses_to_start_when_free_space_remains_low():
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {"GH_ORG_NAME": "Acme", "GHCR_REPO": "software-factory"}
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess(
        [], 0, f"REMOVED=0\nFREE_BYTES={MIN_FREE_BYTES - 1}\n", ""
    ))

    with pytest.raises(RuntimeError, match="only .* GiB free"):
        runtime.reclaim_host_storage(COMMIT)


def test_reclaim_host_storage_warns_when_cleanup_itself_fails():
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {"GH_ORG_NAME": "Acme", "GHCR_REPO": "software-factory"}
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 1, "", "docker unavailable"))

    runtime.reclaim_host_storage(COMMIT)

    runtime.log.assert_called_once_with(
        "Warning: could not prune unused Factory stack images: docker unavailable"
    )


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
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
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
    assert "software-factory-automation-runtime:sha-" + COMMIT in write_env.call_args.args[2]
    assert "docker pull" not in runtime._run_ssh.call_args.args[1]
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
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "DEFAULT_TIMEZONE": "UTC",
    }
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    prev_secret = write_snapshot(prev_values)

    runtime = object.__new__(DeploymentRuntime)
    runtime.domain = "apps.example.com"
    runtime.auth = ("old_user", "old_password")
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

    # The dashboard check reads the Factory Host's own container: the public apex is Vercel-hosted (ADR 0200).
    runtime._run_ssh.return_value = subprocess.CompletedProcess([], 0, f'{{"dashboard_commit": "{OLD_COMMIT}"}}', "")
    with (
        patch("sandbox.deployments._runtime.deploy_dashboard", return_value=0) as mock_dash,
        patch("sandbox.deployments._runtime.httpx.get") as public_get,
        patch("sandbox.deployments._runtime.verify_public_usage") as usage_check,
    ):
        origin = runtime.deploy_dashboard(checkout_dir, OLD_COMMIT)
    assert origin == "https://apps.example.com"
    assert mock_dash.call_args.kwargs["dashboard_commit"] == OLD_COMMIT
    public_get.assert_not_called()
    host_script = runtime._run_ssh.call_args.args[1]
    assert "docker exec sandbox-dashboard-web curl -fsS http://127.0.0.1:3000/api/health" in host_script
    # The apex is Vercel-hosted and refuses /api/t3-usage/*; the canary checks the origin sandboxes use.
    usage_check.assert_called_once_with("https://api.apps.example.com", runtime.auth)


def _dashboard_runtime():
    runtime = object.__new__(DeploymentRuntime)
    runtime.domain = "apps.example.com"
    runtime.origin = "https://apps.example.com"
    runtime.auth = ("user", "password")
    runtime.log = lambda _msg: None
    runtime.values = {}
    runtime._image_vars = {}
    return runtime


@pytest.mark.parametrize(
    ("host_payload", "reported"),
    [('{"dashboard_commit": "968ed45"}', "968ed45"), ("{}", "no commit")],
)
def test_dashboard_check_refuses_a_factory_host_container_on_another_revision(tmp_path, host_payload, reported):
    runtime = _dashboard_runtime()
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 0, host_payload, ""))
    with (
        patch.object(DeploymentRuntime, "_vps_config", return_value=Mock()),
        patch("sandbox.deployments._runtime.deploy_dashboard", return_value=0),
        patch("sandbox.deployments._runtime.httpx.get") as public_get,
        patch("sandbox.deployments._runtime.verify_public_usage") as usage_check,
    ):
        with pytest.raises(RuntimeError, match=f"reports {reported}, expected {COMMIT}"):
            runtime.deploy_dashboard(tmp_path, COMMIT)
    public_get.assert_not_called()
    usage_check.assert_not_called()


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


def test_run_ssh_timeout_never_echoes_the_command_or_registry_token():
    runtime = object.__new__(DeploymentRuntime)
    cfg = SimpleNamespace(host="factory-host.test", port=2222)
    expired = subprocess.TimeoutExpired(["ssh", "printf ghp_secret | docker login"], 900)
    with (
        patch("sandbox.deployments._runtime.build_ssh_cmd", return_value=["ssh", "printf ghp_secret | docker login"]),
        patch("sandbox.deployments._runtime.subprocess.run", side_effect=expired),
    ):
        with pytest.raises(RuntimeError) as error:
            runtime._run_ssh(cfg, "printf ghp_secret | docker login", timeout=900)
    assert str(error.value) == "Factory Host command timed out after 900s."
    assert "ghp_secret" not in str(error.value)


def test_pre_pull_images_logs_in_and_pulls_every_host_image_before_maintenance():
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {"GH_TOKEN": "ghp_tok"}
    runtime._image_vars = {
        COMMIT: {
            "FACTORY_BACKEND_IMAGE": "ghcr.io/acme/backend@sha256:1",
            "FACTORY_AUTOMATION_WORKER_IMAGE": "ghcr.io/acme/worker@sha256:2",
            "FACTORY_AUTOMATION_BASE_IMAGE": "ghcr.io/acme/runtime@sha256:3",
            "DASHBOARD_WEB_IMAGE": "ghcr.io/acme/web@sha256:4",
            "DEPLOYER_WEB_IMAGE": "ghcr.io/acme/deployer@sha256:5",
        }
    }
    runtime.log = Mock()
    runtime._vps_config = Mock(return_value=SimpleNamespace(host="factory-host.test"))
    runtime._run_ssh = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))

    runtime.pre_pull_images(COMMIT)

    script = runtime._run_ssh.call_args.args[1]
    assert "docker pull ghcr.io/acme/backend@sha256:1" in script
    assert "docker pull ghcr.io/acme/web@sha256:4" in script
    assert "deployer" not in script
    assert "docker login ghcr.io" in script
    runtime.log.assert_called_once_with("✓ Pre-pulled 4 Factory Host image reference(s) before maintenance.")
