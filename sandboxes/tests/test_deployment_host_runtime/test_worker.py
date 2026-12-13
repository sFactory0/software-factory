"""A configuration failure before execution becomes a durable failure, not a tight retry loop."""

from sandbox.deployment_host import DeploymentStore
from sandbox.deployment_host import _worker
from sandbox.deployment_host._snapshots import SnapshotStore


def test_worker_persists_preexecution_failure_without_logging_credentials(monkeypatch, tmp_path, caplog):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("docs", commit="a" * 40)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    stopped = []
    calls = []
    def fail(*args):
        calls.append(args)
        raise ValueError("configuration contains private-token-value")
    monkeypatch.setattr(_worker, "execute_job", fail)
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: stopped.append(True))
    _worker.run("docs", store=store, stop=lambda: bool(stopped))
    assert len(calls) == 1
    failed = store.get("docs", job.deploy_id)
    assert failed.status == "failed"
    assert "private-token-value" not in failed.error
    assert "private-token-value" not in caplog.text


def test_worker_fails_a_claimed_job_that_never_started(monkeypatch, tmp_path):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("docs", commit="a" * 40)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    stopped = []

    def fail(database, kind, deploy_id):
        assert database.claim(kind, deploy_id, "pid-test")
        raise ValueError("import failed")

    monkeypatch.setattr(_worker, "execute_job", fail)
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: stopped.append(True))
    _worker.run("docs", store=store, stop=lambda: bool(stopped))

    failed = store.get("docs", job.deploy_id)
    assert failed.status == "failed"
    assert failed.recovery_required is False
    assert failed.claimed_by is None
    assert "ValueError" in failed.error
    assert "import failed" not in failed.error


def test_worker_leaves_a_job_with_recorded_progress_for_explicit_recovery(monkeypatch, tmp_path):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("docs", commit="a" * 40)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    stopped = []

    def fail(database, kind, deploy_id):
        assert database.claim(kind, deploy_id, "pid-test")
        database.update(kind, deploy_id, current_label="Cloning latest main from GitHub")
        raise RuntimeError("ssh connection lost")

    monkeypatch.setattr(_worker, "execute_job", fail)
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: stopped.append(True))
    _worker.run("docs", store=store, stop=lambda: bool(stopped))

    in_progress = store.get("docs", job.deploy_id)
    assert in_progress.status == "cloning"
    assert in_progress.recovery_required is False
    store.mark_interrupted(["docs"])
    assert store.get("docs", job.deploy_id).recovery_required is True


def test_worker_records_its_heartbeat_and_free_space(monkeypatch, tmp_path):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    stopped = []
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: stopped.append(True))
    _worker.run("docs", store=store, stop=lambda: bool(stopped), heartbeat_seconds=0.01)

    status = store.worker_status()
    assert status["docs"]["alive"] is True
    assert status["docs"]["pid"].startswith("pid-")
    assert status["docs"]["free_bytes"] is not None
    assert status["dashboard"]["alive"] is False


def test_worker_records_snapshot_pin_guidance_before_resolving_the_commit(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    config_id = SnapshotStore().put({
        "RESOURCE_PLANE_SSH_HOST": "factory-host.test",
        "RESOURCE_PLANE_SSH_PORT": "2222",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "private-key",
    })
    job = store.enqueue("docs", config_id=config_id)
    resolved, stopped = [], []
    monkeypatch.setattr("sandbox.deployments._source.resolve_main", lambda values: resolved.append(values) or "a" * 40)
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: stopped.append(True))
    _worker.run("docs", store=store, stop=lambda: bool(stopped))
    assert resolved == []
    failed = store.get("docs", job.deploy_id)
    assert failed.status == "failed"
    assert "modal-sandbox host pin" in failed.error
