"""The operator commands the upgrade script and the recovery CLI run inside the Deployment Backend image."""

import json

import pytest

from sandbox.deployment_cli import _operator
from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments import _handoff

NEW, OLD = "a" * 40, "b" * 40
CONFIG = "factory-config-" + "c" * 40


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    store = DeploymentStore(root_dir=tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    store.activate_config(CONFIG)
    return store


def test_an_idle_host_is_quiescent_and_a_running_job_is_not(state):
    assert _operator.main(["handoff-quiescent"]) == 0

    job = state.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    state.claim("dashboard", job.deploy_id, "owner-1")
    with pytest.raises(RuntimeError, match="busy"):
        _operator.main(["handoff-quiescent"])


def test_the_operator_cannot_resume_claims_while_a_handoff_is_pending(state, monkeypatch):
    job = state.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    _handoff.request(state, kind="dashboard", job_id=job.deploy_id, commit=NEW, from_revision=OLD)

    with pytest.raises(RuntimeError, match="handoff is in progress"):
        _operator.main(["resume"])


def test_status_prints_the_pending_handoff_or_null(state, capsys):
    assert _operator.main(["handoff-status"]) == 0
    assert capsys.readouterr().out.strip() == "null"

    job = state.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    _handoff.request(state, kind="dashboard", job_id=job.deploy_id, commit=NEW, from_revision=OLD)
    capsys.readouterr()
    assert _operator.main(["handoff-status"]) == 0
    assert json.loads(capsys.readouterr().out)["job"] == job.deploy_id


def test_complete_is_refused_for_another_revision_and_clear_fails_the_waiting_job(state, monkeypatch):
    job = state.enqueue("dashboard", commit=NEW, config_id=CONFIG)
    _handoff.request(state, kind="dashboard", job_id=job.deploy_id, commit=NEW, from_revision=OLD)
    monkeypatch.setenv("FACTORY_REVISION", OLD)

    with pytest.raises(RuntimeError, match="runs"):
        _operator.main(["handoff-complete", "--job", job.deploy_id, "--commit", NEW])

    assert _operator.main(["handoff-clear"]) == 0
    assert state.get("dashboard", job.deploy_id).status == "failed"
    assert state.control_status()["enabled"] is True
