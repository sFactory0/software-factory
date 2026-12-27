"""Idempotent cleanup of the retired Core Deployment Stack on the Factory Host (ADR 0247)."""

from __future__ import annotations

from types import SimpleNamespace

from sandbox.host_cleanup import (
    HOST_API_ROUTE,
    LEGACY_DEPLOYMENT_DIR,
    cleanup_legacy_deployment_stack,
)


CONFIG = SimpleNamespace(host="factory-host.test", user="root", port=22, key_path="/key", remote_dir="/tmp")


def _runner(outputs: list[str], calls: list):
    queue = list(outputs)

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=queue.pop(0), stderr="")

    return run


def test_a_clean_host_changes_nothing(tmp_path):
    calls: list = []
    applied: list = []
    logs: list[str] = []
    runner = _runner(["DIR=0\nCONTAINERS=0\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n"], calls)

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
        apply_fn=lambda *a, **k: applied.append((a, k)), log_cb=logs.append,
    )

    assert changed is False
    assert len(calls) == 1
    assert applied == []
    assert logs == []


def test_an_old_stack_is_removed_and_the_host_api_route_rewritten(tmp_path):
    calls: list = []
    applied: list = []
    logs: list[str] = []
    runner = _runner([
        "DIR=1\nCONTAINERS=1\nIMAGES=1\nROUTE=conf/apps/dashboard-deployer.caddy\n"
        "ROUTE=conf/apps/deploy.caddy\nHOST_API_DEPLOYMENT=1\n",
        "REMOVED_CONTAINERS=1\nREMOVED_IMAGES=1\nREMOVED_DIR=1\n",
    ], calls)

    def apply(cfg, files, *, delete, offline):
        applied.append((cfg, files, delete, offline))
        return SimpleNamespace(success=True, changed=True, message="updated")

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path,
        dotenv={"APPS_BASE_DOMAIN": "apps.example.com", "SECRETS_STORE_UPSTREAM": "172.24.0.1:8790"},
        runner=runner, apply_fn=apply, log_cb=logs.append,
    )

    assert changed is True
    assert len(calls) == 2
    assert len(applied) == 1
    _cfg, files, delete, offline = applied[0]
    assert set(files) == {HOST_API_ROUTE}
    route = files[HOST_API_ROUTE]
    assert "reverse_proxy factory-backend:8000" in route
    assert "path /secrets-api/*" in route
    assert "/deployment-api" not in route
    assert delete == ["conf/apps/dashboard-deployer.caddy", "conf/apps/deploy.caddy"]
    assert offline is True
    cleanup_script = calls[1][0][-1]
    assert f"rm -rf \"$root\"" in cleanup_script
    assert LEGACY_DEPLOYMENT_DIR in cleanup_script
    assert "/opt/factory-reservations" not in cleanup_script
    assert any("Removed retired Caddy route" in line for line in logs)
    assert any("Rewrote" in line for line in logs)
    assert any("Deleted" in line for line in logs)
    assert any("no backup was taken" in line for line in logs)


def test_old_stack_without_caddy_routes_only_runs_the_host_cleanup(tmp_path):
    calls: list = []
    applied: list = []
    runner = _runner([
        "DIR=1\nCONTAINERS=1\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n",
        "REMOVED_CONTAINERS=1\nREMOVED_IMAGES=0\nREMOVED_DIR=1\n",
    ], calls)

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
        apply_fn=lambda *a, **k: applied.append((a, k)), log_cb=lambda _line: None,
    )

    assert changed is True
    assert applied == []
    assert len(calls) == 2


def test_a_cleanup_failure_raises_instead_of_claiming_success(tmp_path):
    def runner(command, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="denied")

    try:
        cleanup_legacy_deployment_stack(CONFIG, factory_root=tmp_path, dotenv={}, runner=runner)
    except RuntimeError as exc:
        assert "denied" in str(exc)
    else:
        raise AssertionError("a failed inspection must stop the deploy")
