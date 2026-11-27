"""Cloud adapter contracts tested without contacting Modal or mutating a deployment."""

import subprocess
from unittest.mock import Mock, patch

import pytest

from sandbox.deployments._configuration import snapshot_secret, encode_configuration
from sandbox.deployments._runtime import DeploymentRuntime
from sandbox.deployments._source import _git
from sandbox.dashboard_deploy import find_dashboard_source_dir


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


def test_config_snapshot_is_immutable_and_preserves_unknown_keys():
    client = Mock()
    values = {"CUSTOM_FACTORY_SETTING": "value", "WEB_UI_PASSWORD": "password"}
    with patch("sandbox.deployments._configuration.modal.Secret") as secret:
        create = secret.objects.create
        name = snapshot_secret(values, client, "production")
    assert len(name) <= 64
    assert create.call_args.kwargs == {"allow_existing": True, "client": client, "environment_name": "production"}
    stored = create.call_args.args[1]
    assert stored["CUSTOM_FACTORY_SETTING"] == "value"
    assert stored["FACTORY_CONFIG_ID"] == encode_configuration(values)["FACTORY_CONFIG_ID"]


def test_child_deploy_uses_named_snapshot_and_removes_container_identity(tmp_path, monkeypatch):
    runtime = object.__new__(DeploymentRuntime)
    runtime.identity = {"MODAL_TOKEN_ID": "id", "MODAL_TOKEN_SECRET": "secret", "MODAL_ENVIRONMENT": "production"}
    runtime.environment = "production"
    runtime._run = Mock()
    monkeypatch.setenv("MODAL_IS_REMOTE", "1")
    monkeypatch.setenv("MODAL_IDENTITY_TOKEN", "container-identity")
    runtime.deploy_backend(tmp_path, "immutable-config")
    command, root, env = runtime._run.call_args.args
    assert command[-1] == "sandboxes/sandbox/function.py"
    assert env["FACTORY_CONFIG_SECRET"] == "immutable-config"
    assert env["MODAL_TOKEN_ID"] == "id"
    assert "MODAL_IS_REMOTE" not in env and "MODAL_IDENTITY_TOKEN" not in env
    assert root == tmp_path


def test_backend_stop_refuses_app_owning_sandboxes():
    runtime = object.__new__(DeploymentRuntime)
    runtime.client = Mock()
    runtime.environment = "main"
    runtime.function = Mock()
    with patch("sandbox.deployments._runtime.modal.App.lookup") as lookup, patch(
        "sandbox.deployments._runtime.modal.Sandbox.list", return_value=iter([object()])
    ):
        with pytest.raises(RuntimeError, match="running sandbox"):
            runtime.stop_backend()
        lookup.return_value.stop.assert_not_called()


def test_dashboard_retry_refuses_configuration_drift():
    runtime = object.__new__(DeploymentRuntime)
    runtime.previous_configuration = lambda: {"CUSTOM_SETTING": "new-value"}
    with pytest.raises(RuntimeError, match="configuration changed"):
        runtime.use_verified_configuration("factory-config-stale")


def test_cross_workspace_identity_fails_before_any_deployment():
    values = {"MODAL_TOKEN_ID": "id", "MODAL_TOKEN_SECRET": "secret", "GH_TOKEN": "token",
              "GH_ORG_NAME": "example", "WEB_UI_USERNAME": "user", "WEB_UI_PASSWORD": "password",
              "RESOURCE_PLANE_SSH_HOST": "host", "RESOURCE_PLANE_SSH_PRIVATE_KEY": "key",
              "APPS_BASE_DOMAIN": "apps.example.com", "CLOUDFLARE_DNS_API_TOKEN": "cf-token"}
    def function(app, name, **kwargs):
        return Mock(object_id="target-state" if "client" in kwargs else "own-state")
    with patch("sandbox.deployments._runtime.configuration", return_value=values), patch(
        "sandbox.deployments._runtime.modal.Client.from_credentials"
    ), patch("sandbox.deployments._runtime.modal.Function.from_name", side_effect=function), patch(
        "sandbox.deployments._runtime.modal.App.lookup"
    ) as lookup:
        with pytest.raises(ValueError, match="same Modal workspace"):
            DeploymentRuntime(lambda message: None)
        lookup.assert_not_called()


def test_backend_definition_binds_snapshot_instead_of_recapturing_allowlist(tmp_path, monkeypatch):
    from sandbox.config import compile_control_plane_secrets
    monkeypatch.setenv("FACTORY_CONFIG_SECRET", "immutable-config")
    with patch("modal.Secret.from_name") as named, patch("modal.Secret.from_dict") as metadata, patch(
        "sandbox.provenance.resolve_host_software_factory_provenance", return_value={"SOFTWARE_FACTORY_COMMIT": "a" * 40}
    ):
        secrets = compile_control_plane_secrets(tmp_path)
    named.assert_called_once_with("immutable-config")
    assert metadata.call_args.args[0]["FACTORY_MAINTENANCE_TRACKING"] == "1"
    assert metadata.call_args.args[0]["SOFTWARE_FACTORY_COMMIT"] == "a" * 40
    assert secrets == [named.return_value, metadata.return_value]


def test_selected_backend_definition_can_be_validated_without_a_cloud_deployment(monkeypatch):
    from pathlib import Path
    runtime = object.__new__(DeploymentRuntime)
    runtime.identity = {"MODAL_TOKEN_ID": "test-id", "MODAL_TOKEN_SECRET": "test-secret", "MODAL_ENVIRONMENT": "main"}
    runtime.values = {}
    runtime.log = lambda message: None
    monkeypatch.setenv("WEB_UI_USERNAME", "test-user")
    monkeypatch.setenv("WEB_UI_PASSWORD", "test-password")
    monkeypatch.setenv("GH_TOKEN", "test-token")
    runtime.preflight_backend(Path(__file__).resolve().parents[2])


def test_backend_stop_waits_for_old_containers_not_just_idle_inputs(monkeypatch):
    from types import SimpleNamespace
    runtime = object.__new__(DeploymentRuntime)
    runtime.client, runtime.environment = Mock(), "main"
    authority = Mock()
    authority.get_current_stats.side_effect = [
        SimpleNamespace(num_total_runners=1, num_running_inputs=0, backlog=0),
        SimpleNamespace(num_total_runners=0, num_running_inputs=0, backlog=0),
    ]
    runtime.function = Mock(return_value=authority)
    with patch("sandbox.deployments._runtime.modal.App.lookup"), patch(
        "sandbox.deployments._runtime.modal.Sandbox.list", return_value=iter([])
    ), patch("sandbox.deployments._runtime.time.sleep") as sleep:
        runtime.stop_backend()
    assert authority.get_current_stats.call_count == 2
    sleep.assert_called_once()


def test_explicit_modal_environment_overrides_profile_default():
    from sandbox.deployments._configuration import deployment_identity
    selected = deployment_identity({"MODAL_ENVIRONMENT": "staging", "MODAL_TOKENS":
        '[{"name":"primary","active":true,"token_id":"id","token_secret":"secret","environment":"main"}]'})
    assert selected["MODAL_ENVIRONMENT"] == "staging"
