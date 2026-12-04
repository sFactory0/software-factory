"""A job whose snapshot lacks the Factory Host pin stops before commit resolution or SSH."""

import pytest

from sandbox.deployment_host import DeploymentStore
from sandbox.deployment_host import _execution, _locks
from sandbox.deployment_host._snapshots import SnapshotStore
from sandbox.host_key import HostKeyNotPinned

VALUES = {
    "RESOURCE_PLANE_SSH_HOST": "factory-host.test",
    "RESOURCE_PLANE_SSH_PORT": "2222",
    "RESOURCE_PLANE_SSH_PRIVATE_KEY": "private-key",
}


def queued_job(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    config_id = SnapshotStore().put(VALUES)
    return store, store.enqueue("docs", config_id=config_id)


def test_execute_job_refuses_an_unpinned_snapshot_before_resolving_the_commit(
    monkeypatch, tmp_path
):
    store, job = queued_job(monkeypatch, tmp_path)
    resolved, ssh = [], []
    monkeypatch.setattr(
        "sandbox.deployments._source.resolve_main",
        lambda values: resolved.append(values) or "a" * 40,
    )
    monkeypatch.setattr(
        _locks.subprocess, "run", lambda *args, **kwargs: ssh.append(args)
    )
    with pytest.raises(HostKeyNotPinned, match="modal-sandbox host pin"):
        _execution.execute_job(store, "docs", job.deploy_id)
    assert resolved == [] and ssh == []
