"""Preflight check that the deployment machinery matches the target release (ADR 0215 amendment)."""

from __future__ import annotations

import io
import os
from pathlib import Path
import shlex
import tempfile

from dotenv import dotenv_values

from ._coordinator import running_revision


def _remote_env(runtime, path: str) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="machinery-env-") as temporary:
        cfg = runtime._vps_config(Path(temporary) / "vps-key")
        quoted = shlex.quote(path)
        result = runtime._run_ssh(cfg, f"if [ -f {quoted} ]; then cat {quoted}; fi", timeout=30)
    if result.returncode != 0 or not result.stdout.strip():
        return {}
    return {key: value for key, value in dotenv_values(stream=io.StringIO(result.stdout)).items() if value is not None}


def _saved_deployer_release_current(runtime, target_fingerprint: str) -> bool:
    """Whether the verified Factory Backend's saved deployer Vercel release matches this input marker."""
    reader = getattr(runtime, "saved_vercel_dashboards", None)
    if not callable(reader):
        return False
    try:
        status = reader()
    except Exception:
        return False
    data = status.get("data") if isinstance(status, dict) else None
    if not isinstance(data, dict):
        return False
    markers = data.get("input_fingerprints")
    marker = markers.get("deployer") if isinstance(markers, dict) else None
    if not isinstance(marker, str) or marker.strip() != target_fingerprint:
        return False
    deployments = data.get("deployments")
    deployer = deployments.get("deployer") if isinstance(deployments, dict) else None
    return isinstance(deployer, dict) and deployer.get("verified") is True


def _stale_machinery(runtime, plan: dict, commit: str) -> list[str]:
    groups = plan.get("groups") if isinstance(plan.get("groups"), dict) else {}
    stale: list[str] = []
    target_backend = groups.get("deployment-backend")
    if target_backend:
        backend_env = _remote_env(runtime, "/opt/deployment-backend/.env")
        running = (
            backend_env.get("DEPLOYMENT_BACKEND_FINGERPRINT")
            or os.environ.get("FACTORY_ARTIFACT_FINGERPRINT")
            or ""
        ).strip()
        if running and running != "unknown":
            backend_stale = running != target_backend
        else:
            revision = running_revision()
            backend_stale = revision not in {"unknown", commit}
        if backend_stale:
            stale.append("Deployment Backend")

    target_deployer = groups.get("vercel-deployer")
    if target_deployer and not _saved_deployer_release_current(runtime, target_deployer):
        stale.append("Deployment Dashboard")
    return stale


def require_current_machinery(runtime, plan: dict, commit: str) -> None:
    """Refuses a Core Factory Stack deploy while excluded deployment machinery is out of date."""
    stale = _stale_machinery(runtime, plan, commit)
    if not stale:
        return
    names = " and ".join(stale)
    raise RuntimeError(
        f"Core Factory Stack deployment refused: the running {names} is out of date with this release. "
        "Deploy the Core Deployment Stack first from the Factory Dashboard "
        "(Factory Settings → Deployment → Deploy Core Deployment Stack), or run "
        f"`modal-sandbox infra deployment-backend upgrade --commit {commit}`."
    )
