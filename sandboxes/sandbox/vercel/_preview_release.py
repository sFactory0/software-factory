"""The Factory Backend's Vercel Preview release for Deploy Preview Factory (ADR 0212; issue #765).

Only the process that holds the Vercel connection can use it (ADR 0200), so the Deployment Backend's staging job calls
these operations through the authenticated host API. This service runs the existing Vercel modules there, in order:
the FACTORY_INSTANCE_ROLE and NEXT_PUBLIC_DASHBOARD_COMMIT writes to the preview target (before any upload), then
`vercel deploy --environment=preview`, then `vercel alias set` to preview.<APPS_BASE_DOMAIN>. Reads never write.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
import os
import re
from typing import Any

from sandbox.vercel._alias import set_preview_alias
from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._credentials import VercelCredentials
from sandbox.vercel._dashboards import _source_exporter
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import VercelCliSource

PROJECT_KEY = "FACTORY_DASHBOARD_VERCEL_PROJECT_ID"
COMMIT_KEY = "NEXT_PUBLIC_DASHBOARD_COMMIT"
PREVIEW_ENVIRONMENT = "preview"
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


class PreviewReleaseService:
    """Release, read, and alias the Preview environment of the Factory Dashboard Vercel project."""

    def __init__(
        self,
        credentials: VercelCredentials,
        *,
        env: Mapping[str, str] | None = None,
        repository_root: Path | None = None,
        api_factory: Callable[..., VercelApi] = VercelApi,
    ):
        self.credentials = credentials
        self.env = env if env is not None else os.environ
        self.repository_root = repository_root
        self.api_factory = api_factory

    def _session(self) -> tuple[str, str | None, VercelApi]:
        connection = self.credentials.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        token = self.credentials.access_token()
        team = str(connection.get("team_id") or "").strip() or None
        return token, team, self.api_factory(token, team_id=team)

    def _project(self) -> str:
        project = (self.env.get(PROJECT_KEY) or "").strip()
        if not project:
            raise VercelError(f"{PROJECT_KEY} is not set on this Factory Backend.", status=503)
        return project

    def _domain(self) -> str:
        domain = (self.env.get("APPS_BASE_DOMAIN") or "").strip()
        if not domain:
            raise VercelError("APPS_BASE_DOMAIN is not set on this Factory Backend.", status=503)
        return domain

    def release(self, commit: str) -> dict[str, Any]:
        """Write the Preview role and commit, then upload one pinned commit. A refused write creates no deployment."""
        if not _COMMIT.fullmatch(commit or ""):
            raise VercelError("A full 40-character commit is required for a Preview release.", status=400)
        token, team, api = self._session()
        project = self._project()
        try:
            api.set_instance_role(project, PREVIEW_ENVIRONMENT)
            api.set_project_env(project, COMMIT_KEY, commit, target=PREVIEW_ENVIRONMENT)
        except VercelApiError as exc:
            raise VercelError(
                f"Could not write the Preview build variables on Vercel; no deployment was created. {exc}",
                status=exc.status or 502,
            ) from None
        root = self.repository_root or _factory_root()
        source = VercelCliSource(
            root, token, scope=team, exporter=_source_exporter(root, dict(self.env)),
        ).deploy(commit, project, deployment_environment=PREVIEW_ENVIRONMENT)
        return {"deployment_id": source.id, "url": source.url, "state": source.state}

    def deployment_state(self, deployment_id: str) -> dict[str, Any]:
        """The provider's ready state for one Preview deployment. Read-only."""
        _, _, api = self._session()
        body = api.deployment(deployment_id)
        state = str(body.get("readyState") or body.get("state") or "UNKNOWN").upper()
        return {"deployment_id": deployment_id, "state": state}

    def alias(self, deployment_url: str) -> dict[str, Any]:
        """Point preview.<APPS_BASE_DOMAIN> at one Preview deployment and report aliased, failed, or uncertain."""
        token, team, _ = self._session()
        return set_preview_alias(deployment_url, self._domain(), token, scope=team).as_record()


def _factory_root() -> Path:
    from sandbox.config import resolve_factory_root

    return resolve_factory_root()
