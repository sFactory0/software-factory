"""The durable coordinator handoff: claims pause, only the pinned revision completes it, and a host still busy blocks it."""

import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments import _handoff

COMMIT = "a" * 40
OLD = "b" * 40
CONFIG = "factory-config-" + "c" * 40


@pytest.fixture
def store(tmp_path):
    database = DeploymentStore(root_dir=tmp_path)
    database.set_enabled(True)
    database.set_submissions(True)
    return database


def _queued_job(store):
    return store.enqueue("dashboard", commit=COMMIT, config_id=CONFIG)


def test_a_handoff_pauses_claims_and_refuses_a_second_one(store):
    job = _queued_job(store)
    _handoff.request(store, kind="dashboard", job_id=job.deploy_id, commit=COMMIT, from_revision=OLD)

    assert store.control_status()["enabled"] is False
    assert _handoff.pending(store)["job"] == job.deploy_id
    with pytest.raises(_handoff.HandoffError, match="already in progress"):
        _handoff.request(store, kind="dashboard", job_id=job.deploy_id, commit=COMMIT, from_revision=OLD)


def test_only_the_pinned_revision_completes_the_handoff_and_resumes_claims(store, monkeypatch):
    job = _queued_job(store)
    _handoff.request(store, kind="dashboard", job_id=job.deploy_id, commit=COMMIT, from_revision=OLD)

    monkeypatch.setenv("FACTORY_REVISION", OLD)
    with pytest.raises(_handoff.HandoffError, match="runs"):
        _handoff.complete(store, job_id=job.deploy_id, commit=COMMIT)
    assert store.control_status()["enabled"] is False

    monkeypatch.setenv("FACTORY_REVISION", COMMIT)
    with pytest.raises(_handoff.HandoffError, match="No handoff"):
        _handoff.complete(store, job_id="dash-other", commit=COMMIT)
    _handoff.complete(store, job_id=job.deploy_id, commit=COMMIT)

    assert _handoff.pending(store) is None
    assert store.control_status()["enabled"] is True


def test_a_failed_handoff_fails_its_job_and_resumes_claims_unless_kept_paused(store):
    job = _queued_job(store)
    _handoff.request(store, kind="dashboard", job_id=job.deploy_id, commit=COMMIT, from_revision=OLD)

    _handoff.fail(store, reason="The pinned containers could not be started")

    failed = store.get("dashboard", job.deploy_id)
    assert failed.status == "failed"
    assert failed.error == "The pinned containers could not be started"
    assert _handoff.pending(store) is None
    assert store.control_status()["enabled"] is True

    second = _queued_job(store)
    _handoff.request(store, kind="dashboard", job_id=second.deploy_id, commit=COMMIT, from_revision=OLD)
    _handoff.fail(store, reason="Restoration failed", keep_paused=True)
    assert store.control_status()["enabled"] is False


def test_the_host_is_busy_while_work_runs_needs_recovery_holds_maintenance_or_holds_a_reservation(store):
    assert _handoff.blocker(store) is None

    running = _queued_job(store)
    store.claim("dashboard", running.deploy_id, "owner-1")
    assert "is cloning" in _handoff.blocker(store)

    store.mark_interrupted(["dashboard"])
    assert "needs recovery" in _handoff.blocker(store)
    store.resolve_recovery("dashboard", running.deploy_id, "failed")
    assert _handoff.blocker(store) is None

    store.close_admission("owner-2")
    assert "maintenance is owned" in _handoff.blocker(store)
    store.open_admission("owner-2")

    held = [{"purpose": "Live Factory deploy", "scope": "live"}]
    assert "Live Factory deploy" in _handoff.blocker(store, reservations=held)


def test_a_fingerprint_mismatch_cannot_complete_the_handoff(store, monkeypatch):
    job = _queued_job(store)
    _handoff.request(store, kind="dashboard", job_id=job.deploy_id, commit=COMMIT,
                     from_revision=OLD, fingerprint="f" * 64)
    monkeypatch.setenv("FACTORY_REVISION", COMMIT)
    monkeypatch.setenv("FACTORY_ARTIFACT_FINGERPRINT", "e" * 64)

    with pytest.raises(_handoff.HandoffError, match="fingerprint"):
        _handoff.complete(store, job_id=job.deploy_id, commit=COMMIT)

    _handoff.complete(store, job_id=job.deploy_id, commit=COMMIT, fingerprint="f" * 64)
    assert store.control_status()["enabled"] is True
