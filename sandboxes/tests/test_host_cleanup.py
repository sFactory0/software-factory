"""Idempotent, fail-closed cleanup of the retired Core Deployment Stack on the Factory Host (ADR 0247)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from sandbox import host_cleanup
from sandbox.host_cleanup import (
    HOST_API_ROUTE,
    LEGACY_DEPLOYMENT_DIR,
    cleanup_legacy_deployment_stack,
)


CONFIG = SimpleNamespace(host="factory-host.test", user="root", port=22, key_path="/key", remote_dir="/tmp")


def _runner(outputs: list[tuple[int, str] | str], calls: list):
    queue = list(outputs)

    def run(command, **kwargs):
        calls.append((command, kwargs))
        item = queue.pop(0)
        if isinstance(item, tuple):
            returncode, stdout = item
        else:
            returncode, stdout = 0, item
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="denied" if returncode else "")

    return run


def _apply_success(applied: list, *, success: bool = True, message: str = "updated"):
    def apply(cfg, files, *, delete, offline):
        applied.append((cfg, files, delete, offline))
        return SimpleNamespace(success=success, changed=True, message=message)

    return apply


def test_a_clean_host_changes_nothing(tmp_path):
    calls: list = []
    applied: list = []
    logs: list[str] = []
    runner = _runner(["DIR=0\nCONTAINERS=0\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n"], calls)

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
        apply_fn=_apply_success(applied), log_cb=logs.append,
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

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path,
        dotenv={"APPS_BASE_DOMAIN": "apps.example.com", "SECRETS_STORE_UPSTREAM": "172.24.0.1:8790"},
        runner=runner, apply_fn=_apply_success(applied), log_cb=logs.append,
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
    assert cleanup_script.startswith("set -euo pipefail;")
    assert "rm -rf -- \"$root\"" in cleanup_script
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
        apply_fn=_apply_success(applied), log_cb=lambda _line: None,
    )

    assert changed is True
    assert applied == []
    assert len(calls) == 2


def test_route_only_cleanup_deletes_routes_without_docker_cleanup(tmp_path):
    calls: list = []
    applied: list = []
    logs: list[str] = []
    runner = _runner([
        "DIR=0\nCONTAINERS=0\nIMAGES=0\nROUTE=conf/apps/deploy.caddy\nHOST_API_DEPLOYMENT=0\n",
    ], calls)

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
        apply_fn=_apply_success(applied), log_cb=logs.append,
    )

    assert changed is True
    assert len(calls) == 1
    assert len(applied) == 1
    assert applied[0][1] == {}
    assert applied[0][2] == ["conf/apps/deploy.caddy"]
    assert logs == ["Removed retired Caddy route /opt/caddy/conf/apps/deploy.caddy."]


def test_api_only_cleanup_rewrites_route_and_requires_base_domain(tmp_path, monkeypatch):
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    calls: list = []
    applied: list = []
    inspect = "DIR=0\nCONTAINERS=0\nIMAGES=0\nHOST_API_DEPLOYMENT=1\n"

    changed = cleanup_legacy_deployment_stack(
        CONFIG, factory_root=tmp_path, dotenv={"APPS_BASE_DOMAIN": "apps.example.com"},
        runner=_runner([inspect], calls), apply_fn=_apply_success(applied), log_cb=lambda _line: None,
    )
    assert changed is True
    assert len(calls) == 1
    assert applied[0][2] == []
    assert set(applied[0][1]) == {HOST_API_ROUTE}
    assert "/deployment-api" not in applied[0][1][HOST_API_ROUTE]

    calls.clear()
    applied.clear()
    with pytest.raises(RuntimeError, match="Set APPS_BASE_DOMAIN"):
        cleanup_legacy_deployment_stack(
            CONFIG, factory_root=tmp_path, dotenv={},
            runner=_runner([inspect], calls), apply_fn=_apply_success(applied), log_cb=lambda _line: None,
        )
    assert len(calls) == 1
    assert applied == []


def test_a_cleanup_failure_raises_instead_of_claiming_success(tmp_path):
    def runner(command, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="denied")

    with pytest.raises(RuntimeError, match="denied"):
        cleanup_legacy_deployment_stack(CONFIG, factory_root=tmp_path, dotenv={}, runner=runner)


def test_a_removal_failure_after_probe_raises(tmp_path):
    calls: list = []
    applied: list = []
    runner = _runner([
        "DIR=1\nCONTAINERS=0\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n",
        (1, ""),
    ], calls)
    with pytest.raises(RuntimeError, match="denied"):
        cleanup_legacy_deployment_stack(
            CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
            apply_fn=_apply_success(applied), log_cb=lambda _line: None,
        )
    assert len(calls) == 2
    assert applied == []


def test_repeated_cleanup_is_idempotent_and_reports_only_the_first_change(tmp_path):
    calls: list = []
    applied: list = []
    runner = _runner([
        "DIR=1\nCONTAINERS=1\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n",
        "REMOVED_CONTAINERS=1\nREMOVED_IMAGES=0\nREMOVED_DIR=1\n",
        "DIR=0\nCONTAINERS=0\nIMAGES=0\nHOST_API_DEPLOYMENT=0\n",
    ], calls)

    kwargs = {"factory_root": tmp_path, "dotenv": {}, "runner": runner, "apply_fn": _apply_success(applied)}
    assert cleanup_legacy_deployment_stack(CONFIG, log_cb=lambda _line: None, **kwargs) is True
    assert cleanup_legacy_deployment_stack(CONFIG, log_cb=lambda _line: None, **kwargs) is False
    assert len(calls) == 3
    assert len(applied) == 0


def test_an_apply_failure_raises_before_docker_cleanup(tmp_path):
    calls: list = []
    applied: list = []
    runner = _runner([
        "DIR=1\nCONTAINERS=1\nIMAGES=0\nROUTE=conf/apps/deploy.caddy\nHOST_API_DEPLOYMENT=0\n",
    ], calls)
    with pytest.raises(RuntimeError, match="Host Ingress Proxy cleanup failed"):
        cleanup_legacy_deployment_stack(
            CONFIG, factory_root=tmp_path, dotenv={}, runner=runner,
            apply_fn=_apply_success(applied, success=False, message="rejected"), log_cb=lambda _line: None,
        )
    assert len(calls) == 1
    assert len(applied) == 1


def _fake_docker(tmp_path: Path, *, fail_on: str | None = None, images: str = "") -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        f"FAIL_ON = {fail_on!r}\n"
        f"IMAGES = {images!r}\n"
        "args = sys.argv[1:]\n"
        "if FAIL_ON and FAIL_ON in ' '.join(args):\n"
        "    print('docker failed: ' + FAIL_ON, file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "if args[:2] == ['ps', '-aq']:\n"
        "    pass\n"
        "elif args[:2] == ['image', 'ls']:\n"
        "    assert '--format' in args\n"
        "    if IMAGES:\n"
        "        print(IMAGES)\n"
        "elif args[:2] == ['network', 'ls']:\n"
        "    pass\n"
        "elif args[:1] == ['compose']:\n"
        "    pass\n"
        "elif args[:1] == ['image'] or args[:1] == ['network'] or args[:1] == ['rm']:\n"
        "    pass\n"
        "else:\n"
        "    raise SystemExit('unexpected docker args: ' + repr(args))\n",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    return bin_dir


def _run_shell(script: str, bin_dir: Path, *, input_text: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", script], input=input_text, capture_output=True, text=True, timeout=30, check=False,
        env={"PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"},
    )


def test_inspect_script_propagates_docker_probe_failure(tmp_path, monkeypatch):
    root = tmp_path / "deployment-backend"
    root.mkdir()
    monkeypatch.setattr(host_cleanup, "LEGACY_DEPLOYMENT_DIR", str(root))
    bin_dir = _fake_docker(tmp_path, fail_on="ps -aq")

    result = _run_shell(host_cleanup._inspect_script(), bin_dir)

    assert result.returncode != 0
    assert "docker failed" in result.stderr


def test_cleanup_script_fails_closed_on_removal_failure(tmp_path, monkeypatch):
    root = tmp_path / "deployment-backend"
    root.mkdir()
    (root / "marker").write_text("state", encoding="utf-8")
    monkeypatch.setattr(host_cleanup, "LEGACY_DEPLOYMENT_DIR", str(root))
    bin_dir = _fake_docker(tmp_path, fail_on="image ls")

    result = _run_shell(host_cleanup._cleanup_script(), bin_dir)

    assert result.returncode != 0
    assert "REMOVED_" not in result.stdout
    assert root.exists()


def test_cleanup_script_removes_the_directory_once_and_is_idempotent(tmp_path, monkeypatch):
    root = tmp_path / "deployment-backend"
    root.mkdir()
    (root / "state.sqlite3").write_text("old", encoding="utf-8")
    monkeypatch.setattr(host_cleanup, "LEGACY_DEPLOYMENT_DIR", str(root))
    bin_dir = _fake_docker(tmp_path)

    first = _run_shell(host_cleanup._cleanup_script(), bin_dir)
    second = _run_shell(host_cleanup._cleanup_script(), bin_dir)

    assert first.returncode == 0, first.stderr
    assert not root.exists()
    assert "REMOVED_DIR=1" in first.stdout
    assert "REMOVED_CONTAINERS=0" in first.stdout
    assert "REMOVED_IMAGES=0" in first.stdout
    assert second.returncode == 0, second.stderr
    assert "REMOVED_DIR=0" in second.stdout
    assert "REMOVED_CONTAINERS=0" in second.stdout
    assert "REMOVED_IMAGES=0" in second.stdout


def test_cleanup_script_fails_closed_when_image_removal_fails(tmp_path, monkeypatch):
    root = tmp_path / "deployment-backend"
    root.mkdir()
    monkeypatch.setattr(host_cleanup, "LEGACY_DEPLOYMENT_DIR", str(root))
    bin_dir = _fake_docker(
        tmp_path, fail_on="image rm",
        images="software-factory-deployment-backend-api:sha-old",
    )

    result = _run_shell(host_cleanup._cleanup_script(), bin_dir)

    assert result.returncode != 0
    assert "REMOVED_" not in result.stdout
    assert root.exists()
