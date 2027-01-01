"""The commands that change a factory or the host check its reservation before they act (ADR 0188)."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox import dashboard_deploy, state_cli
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


def test_a_factory_database_write_is_refused_while_its_factory_is_reserved(
    factory_reservation_ledger, operator_holds, tmp_path, monkeypatch
):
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


def test_a_factory_database_restore_is_refused_while_its_factory_is_reserved(
    factory_reservation_ledger, operator_holds, tmp_path, monkeypatch
):
    operator_holds("live")
    monkeypatch.setattr(state_cli, "scope_for_factory_db", lambda path: "live")
    ran = []
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: ran.append(args) or 0)

    status = state_cli.main([
        "restore", "--input", str(tmp_path / "backup.db"), "--db-path", str(tmp_path / "factory.db"), "--yes",
    ])

    assert status == 3
    assert ran == []


def test_a_local_factory_database_restore_needs_no_reservation(monkeypatch, tmp_path):
    monkeypatch.setattr(state_cli, "run_reserved", lambda *a, **k: pytest.fail("a Local Factory takes no reservation"))
    ran = []
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: ran.append(args) or 0)

    assert state_cli.main([
        "restore", "--input", str(tmp_path / "backup.db"), "--db-path", str(tmp_path / "factory.db"), "--yes",
    ]) == 0
    assert len(ran) == 1


def test_a_backup_reads_the_factory_database_and_takes_no_reservation(monkeypatch, tmp_path):
    monkeypatch.setattr(state_cli, "run_reserved", lambda *a, **k: pytest.fail("a backup takes no reservation"))
    monkeypatch.setattr(state_cli, "_run_command", lambda *args: 0)

    assert state_cli.main(["backup", "--output", str(tmp_path / "backup.db"), "--db-path", str(tmp_path / "f.db")]) == 0


def test_a_ledger_that_is_the_factory_host_default_is_the_same_one_the_worker_uses(factory_reservation_ledger):
    assert ReservationLedger().path == factory_reservation_ledger.path


def test_host_service_cutover_and_undo_are_refused_while_the_role_is_reserved(operator_holds):
    from sandbox.host_service import _cli as host_service_cli

    operator_holds("live")
    calls = []

    class Manager:
        def cutover(self, **kwargs):
            calls.append(kwargs)
            return {"action": "cutover"}

    with patch.object(host_service_cli, "_build_manager", return_value=Manager()):
        cutover = host_service_cli.main(["cutover", "--role", "live", "--version", "v1.0.0"])
        undo = host_service_cli.main(["cutover", "--role", "live", "--undo"])

    assert cutover == 3 and undo == 3
    assert calls == []


def test_host_service_install_is_refused_while_the_role_is_reserved(operator_holds):
    from sandbox.host_service import _cli as host_service_cli

    operator_holds("staging")
    calls = []

    class Manager:
        def install(self, **kwargs):
            calls.append(kwargs)
            return {"action": "install"}

    with patch.object(host_service_cli, "_build_manager", return_value=Manager()):
        status = host_service_cli.main(["install", "--role", "staging"])

    assert status == 3
    assert calls == []
