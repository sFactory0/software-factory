"""Recovery verifies real checkpoints and gates before releasing an interrupted target."""

from contextlib import nullcontext
import os
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from sandbox.deployment_host import DeploymentStore
from sandbox.deployment_host import _recovery

NEW, OLD = "a" * 40, "b" * 40


def record(**fields):
    return SimpleNamespace(commit=NEW, previous_commit=OLD, previous_config_secret="factory-config-" + "b" * 40,
                           backend_verified=fields.pop("backend_verified", False),
                           dashboard_only=fields.pop("dashboard_only", False),
                           status=fields.pop("status", "backend"), **fields)


def test_finalization_recovers_lost_verification_checkpoint(monkeypatch):
    runtime = Mock()
    runtime.version.return_value = {"commit": NEW}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    monkeypatch.setattr(_recovery, "_dashboard_state", lambda values, commit, **kwargs: ({}, {}))
    monkeypatch.setattr(_recovery, "_wait_dashboard", lambda values, commit, **kwargs: ({}, {}))
    assert _recovery._recover_dashboard(record(), {}, "finalized") == "finalized"
    runtime.verify_backend.assert_called_once_with(NEW)
    runtime.deploy_backend.assert_not_called()


def test_restore_works_when_replacement_backend_is_unreachable(monkeypatch, tmp_path):
    runtime = Mock()
    runtime.version.side_effect = httpx.ConnectError("backend stopped")
    runtime.checkout.return_value = tmp_path
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    monkeypatch.setattr(_recovery, "_wait_dashboard", lambda values, commit, **kwargs: ({}, {}))
    assert _recovery._recover_dashboard(record(), {}, "restored") == "restored"
    runtime.deploy_backend.assert_called_once_with(tmp_path, "factory-config-" + "b" * 40)
    runtime.verify_backend.assert_called_once_with(OLD)


def test_verified_backend_cannot_be_rolled_back_by_dashboard_recovery(monkeypatch):
    runtime = Mock()
    runtime.version.return_value = {"commit": NEW}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    with pytest.raises(RuntimeError, match="new backend was verified"):
        _recovery._recover_dashboard(record(backend_verified=True), {}, "restored")
    runtime.stop_backend.assert_not_called()


def test_interrupted_dashboard_only_build_clears_once_its_live_backend_is_recorded(monkeypatch):
    runtime = Mock()
    runtime.version.return_value = {"commit": OLD}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    monkeypatch.setattr(_recovery, "_wait_dashboard", lambda values, commit, **kwargs: ({}, {}))
    # A dashboard-only retry records the live commit it verified as previous_commit before its release starts.
    interrupted = record(dashboard_only=True, status="building")
    assert _recovery._recover_dashboard(interrupted, {}, "failed") == "failed"
    runtime.verify_backend.assert_not_called()


VALUES ={"APPS_BASE_DOMAIN": "apps.example.com", "WEB_UI_USERNAME": "user", "WEB_UI_PASSWORD": "password"}


def test_dashboard_state_reads_host_api_version_without_host_fallback_health(monkeypatch):
    runtime = Mock()
    calls = []

    def fake_http_json(url, auth=None):
        calls.append((url, auth))
        return {"commit": NEW, "dirty": False, "maintenance_tracking": True}

    monkeypatch.setattr(_recovery, "_http_json", fake_http_json)
    backend, health = _recovery._dashboard_state(VALUES, NEW, runtime=runtime)
    assert backend["commit"] == NEW
    assert health == {}
    assert calls == [("https://api.apps.example.com/api/version", ("user", "password"))]
    runtime.host_dashboard_commit.assert_not_called()


def test_dashboard_state_refuses_a_dirty_backend(monkeypatch):
    monkeypatch.setattr(
        _recovery, "_http_json",
        lambda url, auth=None: {"commit": NEW, "dirty": True, "maintenance_tracking": True},
    )
    with pytest.raises(RuntimeError, match="dirty working tree"):
        _recovery._dashboard_state(VALUES, NEW)


def test_dashboard_finalization_does_not_deploy_a_host_fallback(monkeypatch):
    runtime = Mock()
    runtime.version.return_value = {"commit": NEW}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    monkeypatch.setattr(_recovery, "_dashboard_state", lambda values, commit, **kwargs: ({}, {}))
    monkeypatch.setattr(_recovery, "_wait_dashboard", lambda values, commit, **kwargs: ({}, {}))
    assert _recovery._recover_dashboard(record(), {}, "finalized") == "finalized"
    runtime.deploy_backend.assert_not_called()
    runtime.ensure_images.assert_not_called()
    runtime.deploy_dashboard.assert_not_called()
    runtime.release_vercel_dashboards.assert_called_once_with(NEW, kinds=["dashboard"])


def interrupted_store(tmp_path):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    store.activate_config("factory-config-" + "c" * 40)
    job = store.enqueue("dashboard", commit=NEW)
    assert store.claim("dashboard", job.deploy_id, "old-worker")
    store.close_admission(job.deploy_id)
    store.mark_interrupted(["dashboard"])
    return store, job


def test_recovery_binds_snapshot_and_reopens_both_maintenance_gates(monkeypatch, tmp_path):
    store, job = interrupted_store(tmp_path)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    monkeypatch.setattr("sandbox.deployment_host._execution.write_job_known_hosts",
                        lambda values, path: (path.write_text("pinned\n"), path)[1])
    monkeypatch.setattr(_recovery, "load_snapshot", lambda name: {"CUSTOM_KEY": "bound-value"})
    monkeypatch.setattr(_recovery, "remote_target_lock", lambda kind, values: nullcontext())
    runtime = Mock()
    runtime.maintenance_status.return_value = {"owner": job.deploy_id}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    def verify(rec, values, outcome):
        assert os.environ["FACTORY_DEPLOYMENT_HOST"] == "1"
        assert os.environ["CUSTOM_KEY"] == "bound-value"
        return "finalized"
    monkeypatch.setattr(_recovery, "_recover_dashboard", verify)
    recovered = _recovery.recover("dashboard", job.deploy_id, "finalized", store=store)
    assert recovered.status == "ready" and recovered.backend_verified
    assert not recovered.recovery_required
    assert store.control_status()["maintenance_owner"] is None
    runtime.open_maintenance.assert_called_once_with(job.deploy_id)


def test_another_remote_maintenance_owner_blocks_all_recovery_actions(monkeypatch, tmp_path):
    store, job = interrupted_store(tmp_path)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    monkeypatch.setattr("sandbox.deployment_host._execution.write_job_known_hosts",
                        lambda values, path: (path.write_text("pinned\n"), path)[1])
    monkeypatch.setattr(_recovery, "load_snapshot", lambda name: {})
    monkeypatch.setattr(_recovery, "remote_target_lock", lambda kind, values: nullcontext())
    runtime = Mock()
    runtime.maintenance_status.return_value = {"owner": "another-job"}
    monkeypatch.setattr(_recovery, "DeploymentRuntime", lambda log: runtime)
    action = Mock()
    monkeypatch.setattr(_recovery, "_recover_dashboard", action)
    with pytest.raises(RuntimeError, match="Another deployment"):
        _recovery.recover("dashboard", job.deploy_id, "restored", store=store)
    action.assert_not_called()
    assert store.get("dashboard", job.deploy_id).recovery_required
