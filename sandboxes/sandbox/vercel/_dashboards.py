"""Explicit Vercel submissions for the two Factory dashboards.

Pages and bounded API handlers move to Vercel, while the stateful Factory Backend
stays on the host. Submission and readiness are separate: a deploy call creates the
two pinned deployments and returns; only an operator Refresh checks the provider and
the live health endpoints. No push, timer, or page read creates a deployment.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Any

import httpx

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._service import VercelError

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
DATASET = "vercel-dashboards"
SCOPE = "live"

_PROJECT_ENV = {
    "dashboard": "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
    "deployer": "FACTORY_DEPLOYER_VERCEL_PROJECT_ID",
}
_HEALTH_KEY = {"dashboard": "dashboard_commit", "deployer": "deployer_commit"}


def project_ids(env: dict[str, str] | None = None) -> dict[str, str]:
    values = env if env is not None else os.environ
    return {kind: (values.get(name) or "").strip() for kind, name in _PROJECT_ENV.items()}


class VercelDashboardsService:
    """One saved release record for both dashboards; reads never call Vercel."""

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        connection: Callable[[], dict[str, Any] | None],
        token: Callable[[], str],
        *,
        env: dict[str, str] | None = None,
        api_factory: Callable[..., VercelApi] = VercelApi,
        health: Callable[[str], dict[str, Any]] | None = None,
    ):
        self.snapshots = snapshots
        self.connection = connection
        self.token = token
        self.env = env if env is not None else os.environ
        self.api_factory = api_factory
        self.health = health or _http_health

    def status(self) -> dict[str, Any]:
        row = self.snapshots.read(DATASET, SCOPE)
        if row is None:
            return {"available": False, "data": None, "refreshed_at": None, "attempted_at": None,
                    "error": None, "configured": all(project_ids(self.env).values())}
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else None
        return {
            "available": payload is not None,
            "data": payload,
            "refreshed_at": row.get("refreshed_at"),
            "attempted_at": row.get("attempted_at"),
            "error": row.get("error"),
            "configured": all(project_ids(self.env).values()),
        }

    def deploy(self, commit: str) -> dict[str, Any]:
        clean = (commit or "").strip()
        if not _COMMIT.fullmatch(clean):
            raise VercelError("A full 40-character commit is required for a dashboard release.", status=400)
        connection = self.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        ids = project_ids(self.env)
        missing = [name for name, value in ids.items() if not value]
        if missing:
            raise VercelError(
                "Set FACTORY_DASHBOARD_VERCEL_PROJECT_ID and FACTORY_DEPLOYER_VERCEL_PROJECT_ID first.",
                status=503,
            )
        api = self.api_factory(self.token(), team_id=connection.get("team_id"))
        deployments: dict[str, Any] = {}
        try:
            for kind, project_id in ids.items():
                project = api.project(project_id)
                link = project.get("link") if isinstance(project.get("link"), dict) else {}
                repo_id = link.get("repoId")
                if repo_id is None:
                    raise VercelError(f"Vercel project {project_id} is not connected to a GitHub repository.", status=409)
                branch = str(link.get("productionBranch") or "main")
                api.set_project_env(project_id, "NEXT_PUBLIC_DASHBOARD_COMMIT", clean)
                created = api.create_deployment(
                    project={"id": project_id, "name": project.get("name")},
                    commit=clean,
                    branch=branch,
                    repo_id=str(repo_id),
                )
                deployments[kind] = {
                    "id": created.get("id"),
                    "url": _absolute_url(created.get("url")),
                    "state": created.get("readyState"),
                    "verified": False,
                    "health_commit": None,
                }
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        payload = {
            "commit": clean,
            "deployments": deployments,
            "complete": False,
            "submitted_at": _now(),
        }
        self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        return self.status()

    def refresh(self) -> dict[str, Any]:
        current = self.status()
        payload = current.get("data")
        if not isinstance(payload, dict):
            raise VercelError("No dashboard release has been submitted yet.", status=404)
        connection = self.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        ids = project_ids(self.env)
        if any(not ids.get(kind) for kind in payload.get("deployments", {})):
            raise VercelError("Dashboard Vercel project IDs are not configured.", status=503)
        api = self.api_factory(self.token(), team_id=connection.get("team_id"))
        deployments = {key: dict(value) for key, value in payload.get("deployments", {}).items()}
        try:
            for kind, saved in deployments.items():
                if not saved.get("id"):
                    continue
                deployment = api.deployment(str(saved["id"]))
                saved["url"] = _absolute_url(deployment.get("url") or saved.get("url"))
                saved["state"] = deployment.get("readyState") or saved.get("state")
                if saved["state"] == "READY" and saved.get("url"):
                    health = self.health(str(saved["url"]))
                    saved["health_commit"] = health.get(_HEALTH_KEY.get(kind, "dashboard_commit"))
                    saved["verified"] = saved["health_commit"] == payload.get("commit")
        except VercelApiError as exc:
            self.snapshots.save_failure(DATASET, SCOPE, str(exc), _now())
            return self.status()
        except Exception as exc:  # noqa: BLE001 - a health failure is part of the saved result
            self.snapshots.save_failure(DATASET, SCOPE, str(exc) or type(exc).__name__, _now())
            return self.status()
        payload = {**payload, "deployments": deployments,
                   "complete": bool(deployments) and all(
                       item.get("state") == "READY" and item.get("verified") for item in deployments.values())}
        self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        return self.status()


def _absolute_url(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text if text.startswith(("https://", "http://")) else f"https://{text}"


def _now() -> str:
    from sandbox.apps._models import utc_now_iso

    return utc_now_iso()


def _http_health(url: str) -> dict[str, Any]:
    response = httpx.get(f"{url.rstrip('/')}/api/health", timeout=10, follow_redirects=False)
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}
