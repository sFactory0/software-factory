"""Core Factory Stack preflight refuses stale Deployment Backend or Deployment Dashboard inputs."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from sandbox.deployments._machinery import require_current_machinery

NEW = "a" * 40
BACKEND_FP = "b" * 64
DEPLOYER_FP = "d" * 64
PLAN = {
    "groups": {
        "deployment-backend": BACKEND_FP,
        "deployment-dashboard-fallback": DEPLOYER_FP,
    }
}


def _runtime(*, backend="", deployer="", backend_env_missing=False):
    runtime = SimpleNamespace()
    runtime._vps_config = lambda _path: SimpleNamespace(host="factory.example", port=22)

    def ssh(_cfg, script, timeout=30):
        if "/opt/deployment-backend/.env" in script:
            if backend_env_missing:
                return subprocess.CompletedProcess([], 0, "", "")
            body = f"DEPLOYMENT_BACKEND_FINGERPRINT={backend}\n" if backend else ""
            return subprocess.CompletedProcess([], 0, body, "")
        if "/opt/dashboard-deployer/.env" in script:
            body = ""
            if deployer:
                body = (
                    f"FACTORY_DEPLOYER_WEB_FINGERPRINT={deployer}\n"
                    if len(deployer) == 64 else f"FACTORY_RELEASE_COMMIT={deployer}\n"
                )
            return subprocess.CompletedProcess([], 0, body, "")
        raise AssertionError(f"unexpected host script: {script}")

    runtime._run_ssh = ssh
    return runtime


def test_matching_deployment_machinery_fingerprints_pass_preflight():
    require_current_machinery(_runtime(backend=BACKEND_FP, deployer=DEPLOYER_FP), PLAN, NEW)


def test_stale_deployment_backend_is_refused_with_the_new_button_and_cli_fallback():
    with pytest.raises(RuntimeError) as error:
        require_current_machinery(_runtime(backend="e" * 64, deployer=DEPLOYER_FP), PLAN, NEW)
    message = str(error.value)
    assert "Deployment Backend" in message
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in message
    assert f"modal-sandbox infra deployment-backend upgrade --commit {NEW}" in message


def test_stale_deployment_dashboard_is_refused():
    with pytest.raises(RuntimeError, match="Deployment Dashboard"):
        require_current_machinery(_runtime(backend=BACKEND_FP, deployer="e" * 64), PLAN, NEW)


def test_missing_deployment_dashboard_fingerprint_falls_back_to_its_commit(monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", NEW)
    with pytest.raises(RuntimeError, match="Deployment Dashboard"):
        require_current_machinery(_runtime(backend=BACKEND_FP, deployer="f" * 40), PLAN, NEW)
    require_current_machinery(_runtime(backend=BACKEND_FP, deployer=NEW), PLAN, NEW)


def test_missing_deployment_backend_fingerprint_falls_back_to_running_revision(monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", "f" * 40)
    monkeypatch.delenv("FACTORY_ARTIFACT_FINGERPRINT", raising=False)
    with pytest.raises(RuntimeError, match="Deployment Backend"):
        require_current_machinery(_runtime(backend_env_missing=True, deployer=DEPLOYER_FP), PLAN, NEW)
