"""Operator recovery and upgrades must not stop live work or unrelated sandboxes."""

import importlib
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from sandbox.deployments._configuration import CONFIG_KEY, encode_configuration
from sandbox.deployments._state import DeploymentState


@pytest.fixture
def operations(tmp_path, monkeypatch):
    encoded = encode_configuration({"MODAL_TOKEN_ID": "test-id", "MODAL_TOKEN_SECRET": "test-secret"})
    with patch("sandbox.deployments._configuration.bootstrap_configuration", return_value=encoded):
        module = importlib.import_module("sandbox.deployment_function")
    monkeypatch.setenv(CONFIG_KEY, encoded[CONFIG_KEY])
    state = DeploymentState(root_dir=tmp_path)
    monkeypatch.setattr(module, "DeploymentClient", lambda send: state)
    function = Mock()
    function.get_current_stats.return_value = SimpleNamespace(num_running_inputs=0, backlog=0, num_total_runners=0)
    monkeypatch.setattr(module.modal.Function, "from_name", Mock(return_value=function))
    target = Mock()
    monkeypatch.setattr(module.modal.App, "lookup", Mock(return_value=target))
    return module, state, function, target


def test_upgrade_refuses_to_terminate_sandboxes_and_reopens_admission(operations, monkeypatch):
    module, state, _, target = operations
    monkeypatch.setattr(module.modal.Sandbox, "list", lambda **kwargs: iter([object()]))
    with pytest.raises(RuntimeError, match="running sandboxes"):
        module.prepare_upgrade()
    target.stop.assert_not_called()
    assert state.admission_status()["owner"] is None


def test_upgrade_stops_only_after_drain_and_keeps_gate_closed_until_finish(operations, monkeypatch):
    module, state, _, target = operations
    monkeypatch.setattr(module.modal.Sandbox, "list", lambda **kwargs: iter([]))
    module.prepare_upgrade()
    target.stop.assert_called_once()
    assert state.admission_status()["owner"] == "deployment-backend-upgrade"
    module.finish_upgrade()
    assert state.admission_status()["owner"] is None


def test_prepare_upgrade_ignores_not_yet_deployed_worker_functions(operations, monkeypatch):
    module, state, function, target = operations
    monkeypatch.setattr(module.modal.Sandbox, "list", lambda **kwargs: iter([]))
    missing = Mock()
    missing.get_current_stats.side_effect = module.modal.exception.NotFoundError("not deployed yet")

    def lookup(app_name, name):
        return missing if name == "run_resources_deploy" else function

    monkeypatch.setattr(module.modal.Function, "from_name", lookup)
    module.prepare_upgrade()
    target.stop.assert_called_once()
    assert state.admission_status()["owner"] == "deployment-backend-upgrade"
    module.finish_upgrade()


def test_recovering_interrupted_drain_never_stops_existing_work(operations, monkeypatch):
    module, state, _, target = operations
    record = state.create_dashboard_deploy()
    state.update_dashboard_deploy(record.deploy_id, status="draining")
    state.admit("ongoing-launch", "user work")
    state.close_admission(record.deploy_id)
    runtime = Mock()
    monkeypatch.setattr("sandbox.deployments._runtime.DeploymentRuntime", Mock(return_value=runtime))
    module.recover(deploy_id=record.deploy_id)
    target.stop.assert_not_called()
    runtime.open_maintenance.assert_called_once_with(record.deploy_id)
    assert state.admission_status()["owner"] is None
    assert state.admission_status()["active"] == {"ongoing-launch": "user work"}
    assert state.get_dashboard_deploy(record.deploy_id).status == "failed"


def test_recovering_interrupted_building_releases_gate_without_stopping_work(operations):
    module, state, _, target = operations
    record = state.create_dashboard_deploy()
    state.update_dashboard_deploy(record.deploy_id, status="building")
    module.recover(deploy_id=record.deploy_id)
    target.stop.assert_not_called()
    assert state.get_dashboard_deploy(record.deploy_id).status == "failed"


def test_recovery_refuses_while_a_deployment_worker_is_running(operations):
    module, state, function, target = operations
    record = state.create_dashboard_deploy()
    function.get_current_stats.return_value = SimpleNamespace(num_running_inputs=1, backlog=0)
    with pytest.raises(RuntimeError, match="still running"):
        module.recover(deploy_id=record.deploy_id)
    target.stop.assert_not_called()
    assert state.get_dashboard_deploy(record.deploy_id).status == "queued"
