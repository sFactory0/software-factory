"""Accepted Core Factory Stack Deployments and the rollback that restores them (ADR 0231)."""

from __future__ import annotations

from contextlib import nullcontext
import hashlib
from pathlib import Path

import pytest

from sandbox.deployment_cli import _cli
from sandbox.deployment_host import _acceptance, _rollback
from sandbox.deployment_host._store import DeploymentStore
from sandbox.factory_reservations import deploy_kind_scope

ACCEPTED = "a" * 40
CANDIDATE_DASHBOARD = "b" * 40  # the candidate changed the Factory Dashboard source
CANDIDATE_BACKEND = "c" * 40  # the candidate changed only the backend
CANDIDATE_SCHEMA = "d" * 40  # the candidate changed the factory.db schema owner
TREES = {
    ACCEPTED: {"schema": "schema-v1", "dashboard": "dashboard-v1"},
    CANDIDATE_DASHBOARD: {"schema": "schema-v1", "dashboard": "dashboard-v2"},
    CANDIDATE_BACKEND: {"schema": "schema-v1", "dashboard": "dashboard-v1"},
    CANDIDATE_SCHEMA: {"schema": "schema-v2", "dashboard": "dashboard-v1"},
}
EVIDENCE = {
    "run": "run-1",
    "checklist": {"deployment_readiness": "passed", "default_launch": "passed", "sandbox_access": "passed"},
}


class FakeRuntime:
    calls: list = []
    fail_deploy = False

    def __init__(self, log, **_kwargs):
        pass

    def checkout(self, path, commit):
        root = Path(path)
        (root / "sandboxes/sandbox").mkdir(parents=True)
        (root / "sandboxes/sandbox/factory_db.py").write_text(TREES[commit]["schema"])
        (root / "dashboard").mkdir()
        (root / "dashboard/app.txt").write_text(TREES[commit]["dashboard"])
        return root

    def maintenance_status(self):
        return {"owner": None}

    def close_maintenance(self, owner):
        FakeRuntime.calls.append(("close", owner))
        return {}

    def stop_backend(self):
        FakeRuntime.calls.append(("stop",))

    def deploy_backend(self, root, secret):
        FakeRuntime.calls.append(("deploy", secret))
        if FakeRuntime.fail_deploy:
            raise RuntimeError("backend would not start")

    def verify_backend(self, commit):
        FakeRuntime.calls.append(("verify", commit))

    def release_vercel_dashboards(self, commit, **_kwargs):
        FakeRuntime.calls.append(("release", commit))

    def open_maintenance(self, owner):
        FakeRuntime.calls.append(("open", owner))


@pytest.fixture
def store(tmp_path, monkeypatch):
    FakeRuntime.calls = []
    FakeRuntime.fail_deploy = False
    for module in (_acceptance, _rollback):
        monkeypatch.setattr(module, "load_snapshot", lambda config_id: {})
        monkeypatch.setattr(module, "bound_environment", lambda values, deploy_id: nullcontext())
    monkeypatch.setattr(_rollback, "target_lock", lambda kind, blocking=True: nullcontext())
    monkeypatch.setattr(_rollback, "remote_target_lock", lambda kind, values: nullcontext())
    monkeypatch.setattr(_rollback, "_wait_dashboard", lambda values, commit, timeout=180, runtime=None: None)
    database = DeploymentStore(db_path=tmp_path / "deployment.sqlite3")
    database.set_enabled(True)
    database.set_submissions(True)
    return database


def _ready(store, commit, config_id="cfg-1"):
    record = store.enqueue("dashboard", commit=commit, config_id=config_id)
    store.update("dashboard", record.deploy_id, status="ready")
    return record.deploy_id


def _accept(store, commit=ACCEPTED):
    deploy_id = _ready(store, commit)
    return _acceptance.accept("dashboard", deploy_id, EVIDENCE, store=store, runtime_factory=FakeRuntime)


def test_accept_records_a_ready_deployment_with_its_fingerprints(store, tmp_path):
    accepted = _accept(store)
    assert accepted["commit"] == ACCEPTED
    assert accepted["config_id"] == "cfg-1"
    assert accepted["schema_fingerprint"] == hashlib.sha256(b"schema-v1").hexdigest()
    expected = _acceptance.fingerprints(FakeRuntime(None).checkout(tmp_path / "again", ACCEPTED))
    assert accepted["dashboard_fingerprint"] == expected["dashboard"]
    assert accepted["evidence"] == EVIDENCE


def test_accept_refuses_a_checklist_item_that_did_not_pass(store):
    deploy_id = _ready(store, ACCEPTED)
    failing = {**EVIDENCE, "checklist": {**EVIDENCE["checklist"], "default_launch": "failed"}}
    with pytest.raises(ValueError, match="not passed: default_launch"):
        _acceptance.accept("dashboard", deploy_id, failing, store=store, runtime_factory=FakeRuntime)
    assert _acceptance.accepted_target(store) is None


def test_accept_refuses_a_deployment_that_is_not_ready(store):
    record = store.enqueue("dashboard", commit=ACCEPTED, config_id="cfg-1")
    with pytest.raises(ValueError, match="queued"):
        _acceptance.accept("dashboard", record.deploy_id, EVIDENCE, store=store, runtime_factory=FakeRuntime)


def test_accept_refuses_any_kind_other_than_the_core_factory_stack(store):
    with pytest.raises(ValueError, match="Only the dashboard kind"):
        _acceptance.accept("docs", "docs-1", EVIDENCE, store=store, runtime_factory=FakeRuntime)


def test_accepted_target_is_the_most_recent_acceptance(store):
    first = _accept(store, ACCEPTED)
    second = _accept(store, CANDIDATE_BACKEND)
    assert _acceptance.accepted_target(store)["deploy_id"] == second["deploy_id"]
    assert first["deploy_id"] != second["deploy_id"]


def test_rollback_refuses_without_an_accepted_target(store):
    candidate = _ready(store, CANDIDATE_DASHBOARD)
    with pytest.raises(_rollback.RollbackRefused, match="No Accepted Core Factory Stack Deployment"):
        _rollback.rollback("dashboard", candidate, store=store, runtime_factory=FakeRuntime)
    assert FakeRuntime.calls == []


def test_rollback_refuses_a_schema_change_before_touching_the_host(store):
    _accept(store, ACCEPTED)
    candidate = _ready(store, CANDIDATE_SCHEMA)
    with pytest.raises(_rollback.RollbackRefused, match="changed the Factory Backend schema"):
        _rollback.rollback("dashboard", candidate, store=store, runtime_factory=FakeRuntime)
    assert not [call for call in FakeRuntime.calls if call[0] in {"close", "stop", "deploy"}]


def test_rollback_restores_the_accepted_backend_and_keeps_an_unchanged_dashboard(store):
    accepted = _accept(store, ACCEPTED)
    candidate = _ready(store, CANDIDATE_BACKEND)
    result = _rollback.rollback("dashboard", candidate, store=store, runtime_factory=FakeRuntime)
    assert result == {"kind": "dashboard", "candidate": candidate, "restored": accepted["deploy_id"],
                      "commit": ACCEPTED, "status": "rolled_back"}
    assert FakeRuntime.calls == [("close", candidate), ("stop",), ("deploy", "cfg-1"), ("verify", ACCEPTED),
                                 ("open", candidate)]
    failed = store.get("dashboard", candidate)
    assert failed.status == "failed"
    assert failed.recovery_outcome == "rolled_back"
    assert failed.recovery_required is False


def test_rollback_re_releases_the_accepted_dashboard_only_when_the_candidate_changed_it(store):
    _accept(store, ACCEPTED)
    candidate = _ready(store, CANDIDATE_DASHBOARD)
    _rollback.rollback("dashboard", candidate, store=store, runtime_factory=FakeRuntime)
    assert ("release", ACCEPTED) in FakeRuntime.calls


def test_rollback_records_recovery_required_when_the_restore_fails(store):
    _accept(store, ACCEPTED)
    candidate = _ready(store, CANDIDATE_BACKEND)
    FakeRuntime.fail_deploy = True
    with pytest.raises(RuntimeError, match="backend would not start"):
        _rollback.rollback("dashboard", candidate, store=store, runtime_factory=FakeRuntime)
    failed = store.get("dashboard", candidate)
    assert failed.recovery_required is True
    assert failed.recovery_command.startswith("modal-sandbox deployment recover dashboard " + candidate)


def test_cli_maps_rollback_to_the_core_factory_stack_reservation():
    args = _cli._parser().parse_args(["rollback", "dashboard", "job-1"])
    assert _cli._reservation_for(args) == (deploy_kind_scope("dashboard"), "Deployment rollback dashboard job-1")
    accept = _cli._parser().parse_args(["accept", "dashboard", "job-1", "--evidence", "evidence.json"])
    assert accept.command == "accept" and accept.job_id == "job-1"
