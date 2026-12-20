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
        "vercel-deployer": DEPLOYER_FP,
    }
}


def _saved_state(marker=DEPLOYER_FP, verified=True):
    deployments = {}
    if marker is not None:
        deployments["deployer"] = {"id": "dpl-1", "state": "READY", "verified": verified}
    return {
        "available": True,
        "data": {
            "commit": NEW,
            "deployments": deployments,
            "input_fingerprints": {"deployer": marker} if marker is not None else {},
        },
        "refreshed_at": "2026-12-20T00:00:00Z",
        "attempted_at": "2026-12-20T00:00:00Z",
        "error": None,
    }


def _runtime(*, backend="", saved=None, backend_env_missing=False, api_error=None):
    runtime = SimpleNamespace()
    runtime._vps_config = lambda _path: SimpleNamespace(host="factory.example", port=22)

    def ssh(_cfg, script, timeout=30):
        if "/opt/deployment-backend/.env" in script:
            if backend_env_missing:
                return subprocess.CompletedProcess([], 0, "", "")
            body = f"DEPLOYMENT_BACKEND_FINGERPRINT={backend}\n" if backend else ""
            return subprocess.CompletedProcess([], 0, body, "")
        raise AssertionError(f"unexpected host script: {script}")

    runtime._run_ssh = ssh

    def saved_vercel_dashboards():
        if api_error is not None:
            raise api_error
        return _saved_state() if saved is None else saved

    runtime.saved_vercel_dashboards = saved_vercel_dashboards
    return runtime


def test_matching_deployment_machinery_fingerprints_pass_preflight():
    require_current_machinery(_runtime(backend=BACKEND_FP), PLAN, NEW)


def test_stale_deployment_backend_is_refused_with_the_new_button_and_cli_fallback():
    with pytest.raises(RuntimeError) as error:
        require_current_machinery(_runtime(backend="e" * 64), PLAN, NEW)
    message = str(error.value)
    assert "Deployment Backend" in message
    assert "Factory Settings → Deployment → Deploy Core Deployment Stack" in message
    assert f"modal-sandbox infra deployment-backend upgrade --commit {NEW}" in message
    assert "infra deployer" not in message


def test_stale_deployment_dashboard_saved_input_marker_is_refused():
    with pytest.raises(RuntimeError, match="Deployment Dashboard"):
        require_current_machinery(
            _runtime(backend=BACKEND_FP, saved=_saved_state(marker="e" * 64)), PLAN, NEW,
        )


@pytest.mark.parametrize(
    "saved",
    [
        {"available": False, "data": None},
        {"available": True, "data": {"commit": NEW, "deployments": {"deployer": {"verified": True}}}},
        _saved_state(marker=None),
        _saved_state(verified=False),
    ],
    ids=["missing", "missing-marker", "no-marker", "unverified"],
)
def test_missing_or_unverified_saved_deployment_dashboard_state_is_refused(saved):
    with pytest.raises(RuntimeError, match="Deployment Dashboard"):
        require_current_machinery(_runtime(backend=BACKEND_FP, saved=saved), PLAN, NEW)


def test_unreadable_backend_dashboard_api_is_refused_as_stale():
    with pytest.raises(RuntimeError, match="Deployment Dashboard"):
        require_current_machinery(
            _runtime(backend=BACKEND_FP, api_error=RuntimeError("backend unavailable")), PLAN, NEW,
        )


def test_matching_saved_deployment_dashboard_marker_and_verified_state_passes():
    require_current_machinery(
        _runtime(backend=BACKEND_FP, saved=_saved_state(marker=DEPLOYER_FP, verified=True)), PLAN, NEW,
    )


def test_missing_deployment_backend_fingerprint_falls_back_to_running_revision(monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", "f" * 40)
    monkeypatch.delenv("FACTORY_ARTIFACT_FINGERPRINT", raising=False)
    with pytest.raises(RuntimeError, match="Deployment Backend"):
        require_current_machinery(_runtime(backend_env_missing=True), PLAN, NEW)
