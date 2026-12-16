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

    target_deployer = groups.get("deployment-dashboard-fallback")
    if target_deployer:
        deployer_env = _remote_env(runtime, "/opt/dashboard-deployer/.env")
        running_fp = (deployer_env.get("FACTORY_DEPLOYER_WEB_FINGERPRINT") or "").strip()
        if running_fp:
            deployer_stale = running_fp != target_deployer
        else:
            commit_label = (
                deployer_env.get("FACTORY_RELEASE_COMMIT")
                or deployer_env.get("NEXT_PUBLIC_DASHBOARD_COMMIT")
                or ""
            ).strip()
            deployer_stale = commit_label != commit
        if deployer_stale:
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
        f"`modal-sandbox infra deployment-backend upgrade --commit {commit}` and "
        f"`modal-sandbox infra deployer --commit {commit}`."
    )
