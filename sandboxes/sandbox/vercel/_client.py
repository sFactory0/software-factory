"""The small, typed part of Vercel's REST API that the Vercel Connection and factory dashboard hosting need."""

from __future__ import annotations

import urllib.parse
from typing import Any

from sandbox.vercel._device import Transport, http_transport

API_BASE = "https://api.vercel.com"
# Vercel environments a dashboard build variable can be scoped to (Hobby has no custom environments).
ENV_TARGETS = ("production", "preview")
# The FACTORY_INSTANCE_ROLE each Vercel environment's dashboard declares; it fails closed without one (issue #765).
INSTANCE_ROLES = {"production": "live", "preview": "staging"}


class VercelApiError(RuntimeError):
    """A Vercel REST request failed; the message is safe to show and never contains the token."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class VercelApi:
    def __init__(self, token: str, *, team_id: str | None = None, transport: Transport | None = None,
                 base_url: str = API_BASE):
        self.token = token
        self.team_id = team_id
        self.transport = transport or http_transport()
        self.base_url = base_url.rstrip("/")

    def _call(self, method: str, path: str, *, payload: dict[str, Any] | None = None,
              params: dict[str, str] | None = None) -> dict[str, Any]:
        query = dict(params or {})
        if self.team_id:
            query["teamId"] = self.team_id
        url = f"{self.base_url}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        status, body = self.transport(method, url, json=payload, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
        })
        if status >= 400:
            raise VercelApiError(self._message(status, body), status=status)
        return body if isinstance(body, dict) else {"value": body}

    @staticmethod
    def _message(status: int, body: dict[str, Any]) -> str:
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else body.get("message")
        message = str(message)[:300] if message else f"Vercel returned HTTP {status}."
        if status == 401:
            return "Vercel sign-in expired. Reconnect in Factory Settings."
        if status == 403:
            return f"Vercel refused the request: {message}"
        if status == 404:
            return "The Vercel project or deployment was not found."
        if status == 429:
            return "Vercel rate-limited the request. Try again later."
        return f"Vercel request failed: {message}"

    def user(self) -> dict[str, Any]:
        body = self._call("GET", "/v2/user")
        return body.get("user") if isinstance(body.get("user"), dict) else {}

    def teams(self) -> list[dict[str, Any]]:
        body = self._call("GET", "/v2/teams", params={"limit": "100"})
        teams = body.get("teams")
        return [team for team in teams if isinstance(team, dict)] if isinstance(teams, list) else []

    def projects(self) -> list[dict[str, Any]]:
        body = self._call("GET", "/v9/projects", params={"limit": "100"})
        projects = body.get("projects")
        return [project for project in projects if isinstance(project, dict)] if isinstance(projects, list) else []

    def project(self, project_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v9/projects/{urllib.parse.quote(project_id, safe='')}")

    def create_deployment(self, *, project: dict[str, Any], commit: str, branch: str,
                          repo_id: str) -> dict[str, Any]:
        # The Vercel SDK types a GitHub repoId as a number; accept a numeric string from stored records.
        git_repo_id: int | str = int(repo_id) if str(repo_id).isdigit() else repo_id
        payload = {
            "name": str(project.get("name") or ""),
            "project": str(project.get("id") or ""),
            "target": "production",
            "gitSource": {
                "type": "github",
                "repoId": git_repo_id,
                "ref": branch,
                "sha": commit,
            },
            "meta": {"factory": "software-factory", "factoryCommit": commit},
        }
        return self._call(
            "POST", "/v13/deployments",
            params={"forceNew": "1", "skipAutoDetectionConfirmation": "1"},
            payload=payload,
        )

    def set_project_env(self, project_id: str, key: str, value: str, *, target: str = "production") -> dict[str, Any]:
        """Create or update one plain build variable scoped to ``production`` (default) or ``preview``.

        Vercel has no per-deployment environment body for a Git deployment, so a
        build-time revision marker must be written to the project before submission.
        A Preview build reads only the ``preview`` scope (ADR 0203; issue #765).
        """
        if target not in ENV_TARGETS:
            raise ValueError(f"Unknown Vercel environment target '{target}'.")
        return self._call(
            "POST",
            f"/v10/projects/{urllib.parse.quote(project_id, safe='')}/env",
            params={"upsert": "true"},
            payload={"key": key, "value": value, "type": "plain", "target": [target]},
        )

    def set_instance_role(self, project_id: str, environment: str) -> dict[str, Any]:
        """Declare the Factory role a dashboard runs as in one Vercel environment (ADR 0184; issue #765)."""
        if environment not in INSTANCE_ROLES:
            raise ValueError(f"Unknown Vercel environment '{environment}' for the instance role.")
        return self.set_project_env(
            project_id, "FACTORY_INSTANCE_ROLE", INSTANCE_ROLES[environment], target=environment,
        )

    def deployments(self, project_id: str, *, limit: int = 20, target: str = "production") -> list[dict[str, Any]]:
        body = self._call(
            "GET",
            "/v6/deployments",
            params={"projectId": project_id, "limit": str(limit), "target": target},
        )
        rows = body.get("deployments")
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    def deployment(self, deployment_id: str) -> dict[str, Any]:
        return self._call(
            "GET", f"/v13/deployments/{urllib.parse.quote(deployment_id, safe='')}",
            params={"withGitRepoInfo": "true"},
        )

    def cancel_deployment(self, deployment_id: str) -> dict[str, Any]:
        return self._call(
            "POST", f"/v12/deployments/{urllib.parse.quote(deployment_id, safe='')}/cancel",
        )
