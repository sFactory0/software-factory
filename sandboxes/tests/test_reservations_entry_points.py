"""The commands and services that change a factory or the host check its reservation before they act (ADR 0188)."""

from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from sandbox import dashboard_deploy, state_cli
from sandbox.deployment_cli import _cli as deployment_cli
from sandbox.deployment_host import DeploymentStore, _server, _worker
from sandbox.factory_reservations import ReservationLedger

CONFIG = SimpleNamespace(host="factory-host.test", user="root", port=22)


@pytest.fixture
def operator_holds(factory_reservation_ledger):
    """Returns a function that makes another agent hold a scope, as an operator session would."""

    def hold(scope: str) -> dict:
        return factory_reservation_ledger.acquire(scope=scope, owner="agent-a", purpose="verify", ttl_seconds=600)

    return hold


def test_a_staging_deploy_is_refused_while_another_agent_holds_the_staging_factory(operator_holds):
    operator_holds("staging")

    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config", return_value=CONFIG), \
            patch("sandbox.dashboard_deploy.deploy_staging") as deploy:
        status = dashboard_deploy.main(["--staging"])

    assert status == 3
    deploy.assert_not_called()


def test_a_live_deploy_proceeds_while_the_staging_factory_is_reserved(factory_reservation_ledger, operator_holds):
    staging = operator_holds("staging")

    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config", return_value=CONFIG), \
            patch("sandbox.dashboard_deploy.deploy_dashboard", return_value=0) as deploy:
        status = dashboard_deploy.main([])

    assert status == 0
    deploy.assert_called_once()
    assert [row["id"] for row in factory_reservation_ledger.status()] == [staging["id"]]


def test_a_staging_teardown_proceeds_while_the_live_factory_is_reserved(operator_holds):
    operator_holds("live")

    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config", return_value=CONFIG), \
            patch("sandbox.dashboard_deploy.teardown_staging", return_value=0) as teardown:
        status = dashboard_deploy.main(["--staging", "--down"])

    assert status == 0
    teardown.assert_called_once()


def test_a_live_deploy_is_refused_while_the_factory_host_is_reserved(operator_holds):
    operator_holds("host")

    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config", return_value=CONFIG), \
            patch("sandbox.dashboard_deploy.deploy_dashboard") as deploy:
        status = dashboard_deploy.main([])

    assert status == 3
    deploy.assert_not_called()


def test_the_deployment_dashboard_deploy_is_retired_without_holding_the_factory_host(operator_holds):
    import contextlib
    import io

    held = operator_holds("live")
    stderr = io.StringIO()
    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config") as config, \
            contextlib.redirect_stderr(stderr):
        status = dashboard_deploy.deployer_main([])

    assert status == 1
    config.assert_not_called()
    assert "retired" in stderr.getvalue()
    # A refused retired command takes no reservation.
    assert [row["id"] for row in ReservationLedger().status()] == [held["id"]]


def test_the_deployment_dashboard_command_takes_no_reservation(monkeypatch):
    monkeypatch.setattr(dashboard_deploy, "deployer_main", dashboard_deploy.deployer_main)
    with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config") as config:
        assert dashboard_deploy.deployer_main([]) == 1
    config.assert_not_called()


def test_a_factory_database_write_is_refused_while_its_factory_is_reserved(factory_reservation_ledger, operator_holds, tmp_path, monkeypatch):
    operator_holds("live")
    monkeypatch.setattr(state_cli, "scope_for_factory_db", lambda path: "live")
    ran = []
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: ran.append(args) or 0)

    status = state_cli.main(["migrate", "--from-dir", str(tmp_path), "--db-path", str(tmp_path / "factory.db")])

    assert status == 3
    assert ran == []


def test_a_local_factory_database_write_needs_no_reservation(monkeypatch, tmp_path):
    monkeypatch.setattr(state_cli, "run_reserved", lambda *a, **k: pytest.fail("a Local Factory takes no reservation"))
    ran = []
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: ran.append(args) or 0)

    assert state_cli.main(["migrate", "--from-dir", str(tmp_path), "--db-path", str(tmp_path / "factory.db")]) == 0
    assert len(ran) == 1


def test_a_backup_reads_the_factory_database_and_takes_no_reservation(monkeypatch, tmp_path):
    monkeypatch.setattr(state_cli, "run_reserved", lambda *a, **k: pytest.fail("a backup takes no reservation"))
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: 0)

    assert state_cli.main(["backup", "--output", str(tmp_path / "backup.db"), "--db-path", str(tmp_path / "f.db")]) == 0


@pytest.mark.parametrize(
    ("command", "kind", "expected_scope"),
    [("restore", None, "host"), ("import", None, "host"), ("recover", "dashboard", "live"),
     ("recover", "resources", "host"), ("recover", "docs", None), ("status", None, None)],
)
def test_deployment_backend_commands_reserve_the_scope_they_change(command, kind, expected_scope):
    scope, _purpose = deployment_cli._reservation_for(SimpleNamespace(command=command, kind=kind, job_id="job"))

    assert scope == expected_scope


def test_a_dashboard_deployment_waits_in_the_queue_while_the_live_factory_is_reserved(
    factory_reservation_ledger, operator_holds, tmp_path, monkeypatch
):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    job = store.enqueue("dashboard", commit="a" * 40)
    operator_holds("live")
    ran = []
    sleeps = []
    monkeypatch.setattr(_worker, "execute_job", lambda *args: ran.append(args))
    monkeypatch.setattr(_worker.time, "sleep", lambda duration: sleeps.append(duration))

    _worker.run("dashboard", store=store, stop=lambda: len(sleeps) >= 1)

    assert ran == []
    assert store.get("dashboard", job.deploy_id).status == "queued"


def test_a_dashboard_deployment_holds_the_live_reservation_while_it_executes(
    factory_reservation_ledger, tmp_path, monkeypatch
):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    store.enqueue("dashboard", commit="a" * 40)
    seen_during_execution = []

    def execute(_store, _kind, _deploy_id):
        seen_during_execution.append([(row["scope"], row["owner"]) for row in factory_reservation_ledger.status()])

    monkeypatch.setattr(_worker, "execute_job", execute)

    _worker.run("dashboard", store=store, stop=lambda: bool(seen_during_execution))

    assert seen_during_execution == [[("live", "deployment worker")]]
    assert factory_reservation_ledger.status() == []


def test_a_docs_deployment_takes_no_factory_reservation(factory_reservation_ledger, tmp_path, monkeypatch):
    store = DeploymentStore(tmp_path)
    store.set_enabled(True)
    store.set_submissions(True)
    store.enqueue("docs", commit="a" * 40)
    seen = []
    monkeypatch.setattr(_worker, "execute_job", lambda *args: seen.append(factory_reservation_ledger.status()))

    _worker.run("docs", store=store, stop=lambda: bool(seen))

    assert seen == [[]]


class QueueStub:
    def __init__(self):
        self.queued = []

    def control_status(self):
        return {"enabled": True, "submissions": True, "active_config": "factory-config-" + "a" * 40}

    def list_jobs(self, _kind=None):
        return []

    def enqueue(self, kind, commit=None):
        self.queued.append((kind, commit))
        raise AssertionError("A refused submission must not reach the queue.")


def test_a_dashboard_submission_is_refused_with_409_while_the_live_factory_is_reserved(
    factory_reservation_ledger, operator_holds, monkeypatch
):
    operator_holds("live")
    store = QueueStub()
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")

    response = TestClient(_server.app).post(
        "/api/dashboard/deploy", auth=("operator", "secret"), json={"commit": "1" * 40},
    )

    assert response.status_code == 409
    assert "agent-a" in response.json()["detail"]
    assert store.queued == []


def test_a_ledger_that_is_the_factory_host_default_is_the_same_one_the_worker_uses(factory_reservation_ledger):
    assert ReservationLedger().path == factory_reservation_ledger.path
