"""Vercel Hosting: sign in once on the Factory Host, link projects, and deploy only on request."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sandbox.env_store import resolve_gh_org, resolve_gh_token
from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._device import DeviceFlow, Transport, VercelAuthError
from sandbox.vercel._github import (
    FACTORY_IMAGE_WORKFLOW,
    GitHubRepoFiles,
    VercelGitHubError,
    disabled,
    with_automatic_deployments_disabled,
)
from sandbox.vercel._models import VercelRecordError, hosting_public, valid_commit


class VercelError(RuntimeError):
    """A Vercel Hosting action failed; the message is safe to show and never holds a token."""

    def __init__(self, message: str, *, status: int = 502, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def _iso(value: float | None) -> str | None:
    return datetime.fromtimestamp(float(value), UTC).isoformat() if value else None


def deployment_public(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    url = str(row.get("url") or "")
    return {
        "id": row.get("deployment_id"),
        "commit": row.get("commit_sha"),
        "url": url if url.startswith(("http://", "https://")) else (f"https://{url}" if url else None),
        "state": row.get("state"),
        "target": row.get("target"),
        "error": row.get("error"),
        "created_at": _iso(row.get("created")),
        "updated_at": _iso(row.get("updated")),
    }


class VercelService:
    def __init__(
        self,
        store,
        hosting,
        *,
        owner_token: Callable[[], tuple[str, str]] | None = None,
        transport: Transport | None = None,
        github: Callable[[str], GitHubRepoFiles] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.hosting = hosting
        self.owner_token = owner_token or (lambda: (resolve_gh_org(), resolve_gh_token()))
        self.transport = transport
        self.github = github or (lambda token: GitHubRepoFiles(token))
        self.clock = clock
        self.device = DeviceFlow(transport, clock=clock)

    # ---- connection and sign-in -------------------------------------------------------------------

    def connection_view(self, attempt_override: dict[str, Any] | None = None) -> dict[str, Any]:
        connection = self.store.connection()
        attempt = attempt_override if attempt_override is not None else self.store.attempt()
        if attempt and attempt.get("expires_at", 0) <= self.clock() and attempt.get("status") in (None, "pending"):
            self.store.clear_attempt()
            attempt = {"status": "expired", "detail": "Sign-in expired. Start again."}
        return {
            "connected": connection is not None,
            "account": None if connection is None else {
                "id": connection["account_id"], "name": connection["account_name"],
                "email": connection["account_email"],
            },
            "team": None if connection is None or not connection["team_id"] else {
                "id": connection["team_id"], "slug": connection["team_slug"], "name": connection["team_name"],
            },
            "teams": [] if connection is None else connection["teams"],
            "attempt": self._public_attempt(attempt),
            "error": None,
        }

    @staticmethod
    def _public_attempt(attempt: dict[str, Any] | None) -> dict[str, Any] | None:
        if not attempt:
            return None
        return {
            "status": attempt.get("status") or "pending",
            "detail": attempt.get("detail") or "",
            "user_code": attempt.get("user_code"),
            "verification_uri": attempt.get("verification_uri"),
            "verification_uri_complete": attempt.get("verification_uri_complete"),
            "expires_at": attempt.get("expires_at"),
        }

    def sign_in_start(self) -> dict[str, Any]:
        live = self.store.attempt()
        if live and live.get("status") == "pending" and live.get("expires_at", 0) > self.clock():
            return self.connection_view(live)
        try:
            started = self.device.start()
        except VercelAuthError as exc:
            raise VercelError(str(exc), status=502, code=exc.code) from None
        started.update(status="pending", detail="Open the Vercel page and enter the code. This page updates automatically.")
        self.store.save_attempt(started, next_poll_at=self.clock() + started["interval"])
        return self.connection_view(started)

    def sign_in_poll(self) -> dict[str, Any]:
        attempt = self.store.attempt()
        if attempt is None:
            return self.connection_view()
        if attempt.get("expires_at", 0) <= self.clock():
            self.store.clear_attempt()
            return self.connection_view({"status": "expired", "detail": "Sign-in expired. Start again."})
        if self.clock() < float(attempt.get("next_poll_at") or 0):
            return self.connection_view(attempt)
        try:
            state, body = self.device.poll(str(attempt["device_code"]))
        except VercelAuthError as exc:
            self.store.clear_attempt()
            raise VercelError(str(exc), status=502, code=exc.code) from None
        if state in ("pending", "slow_down"):
            attempt["status"] = "pending"
            attempt["detail"] = "Waiting for Vercel approval…"
            if state == "slow_down":
                attempt["interval"] = int(attempt.get("interval") or 5) + 5
            self.store.save_attempt(attempt, next_poll_at=self.clock() + int(attempt["interval"]))
            return self.connection_view(attempt)
        if state == "failed":
            attempt.update(status="failed", detail="Vercel approval was denied or expired. Start again.")
            attempt.pop("device_code", None)
            self.store.save_attempt(attempt)
            return self.connection_view(attempt)
        return self._finish_sign_in(body)

    def _finish_sign_in(self, tokens: dict[str, Any]) -> dict[str, Any]:
        token = str(tokens["access_token"])
        expires_at = self.clock() + int(tokens.get("expires_in") or 3600)
        try:
            account = VercelApi(token, team_id=None, transport=self.transport).user()
            teams = VercelApi(token, team_id=None, transport=self.transport).teams()
        except VercelApiError as exc:
            # The token is valid, so keep it and let the card offer a refresh instead of another sign-in.
            self.store.save_connection(
                account_id="", account_name=None, account_email=None, teams=[], team=None,
                access_token=token, refresh_token=tokens.get("refresh_token"), expires_at=expires_at,
            )
            view = self.connection_view()
            view["error"] = str(exc)
            return view
        teams = [self._team_public(team) for team in teams]
        default_team = next((team for team in teams if team.get("id") == account.get("defaultTeamId")), None)
        self.store.save_connection(
            account_id=str(account.get("id") or ""),
            account_name=account.get("name"),
            account_email=account.get("email"),
            teams=teams,
            team=default_team,
            access_token=token,
            refresh_token=tokens.get("refresh_token"),
            expires_at=expires_at,
        )
        return self.connection_view()

    def sign_in_cancel(self) -> dict[str, Any]:
        self.store.clear_attempt()
        return self.connection_view()

    def disconnect(self) -> dict[str, Any]:
        connection = self.store.connection()
        if connection:
            self.device.revoke(connection["access_token"])
        self.store.clear_connection()
        return self.connection_view()

    def refresh_account(self) -> dict[str, Any]:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401, code="not_connected")
        token = self._access_token()
        connection = self.store.connection() or connection
        try:
            account = VercelApi(token, team_id=None, transport=self.transport).user()
            teams = VercelApi(token, team_id=None, transport=self.transport).teams()
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        teams = [self._team_public(team) for team in teams]
        team = next((item for item in teams if item.get("id") == connection["team_id"]), None)
        self.store.save_connection(
            account_id=str(account.get("id") or ""), account_name=account.get("name"),
            account_email=account.get("email"), teams=teams, team=team,
            access_token=token, refresh_token=connection["refresh_token"], expires_at=connection["expires_at"],
        )
        return self.connection_view()

    @staticmethod
    def _team_public(team: dict[str, Any]) -> dict[str, Any]:
        return {"id": str(team.get("id") or ""), "slug": team.get("slug"), "name": team.get("name")}

    def select_team(self, team_id: str | None) -> dict[str, Any]:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401, code="not_connected")
        team = None if not team_id else next(
            (item for item in connection["teams"] if item.get("id") == team_id), None
        )
        if team_id and team is None:
            raise VercelError("That Vercel team is not one the connected account belongs to.", status=400)
        self.store.set_team(team)
        return self.connection_view()

    def list_projects(self) -> dict[str, Any]:
        api = self._api()
        try:
            projects = api.projects()
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        return {"projects": [self._project_public(project) for project in projects]}

    @staticmethod
    def _project_public(project: dict[str, Any]) -> dict[str, Any]:
        link = project.get("link") if isinstance(project.get("link"), dict) else {}
        return {
            "id": str(project.get("id") or ""),
            "name": str(project.get("name") or ""),
            "framework": project.get("framework"),
            "repo": f"{link.get('org')}/{link.get('repo')}" if link.get("org") and link.get("repo") else None,
            "repo_id": str(link["repoId"]) if link.get("repoId") is not None else None,
            "branch": link.get("productionBranch"),
        }

    # ---- hosting link -----------------------------------------------------------------------------

    def hosting_view(self, repo: str) -> dict[str, Any]:
        record = self.hosting.read(repo)
        latest = deployment_public(self.store.latest_deployment(repo))
        warning = None
        if record and record.get("automatic_deployments"):
            warning = "Automatic Git deployments are on. Prepare the repository before deploying so pushes do not build."
        return {
            "repo": repo,
            "linked": record is not None,
            "connected": self.store.connection() is not None,
            "project": hosting_public(record),
            "latest": latest,
            "warning": warning,
        }

    def link(self, repo: str, project_id: str) -> dict[str, Any]:
        if not project_id.strip():
            raise VercelError("Choose a Vercel project to link.", status=400)
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        api = self._api(connection)
        try:
            project = api.project(project_id)
            if not project.get("link"):
                project = next((item for item in api.projects() if str(item.get("id")) == str(project_id)), project)
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        link = project.get("link") if isinstance(project.get("link"), dict) else {}
        owner, token = self._github_credentials()
        expected = f"{owner}/{repo}".casefold()
        actual = f"{link.get('org')}/{link.get('repo')}".casefold() if link.get("org") and link.get("repo") else ""
        if link.get("type") != "github" or not actual:
            raise VercelError(
                f"Connect the Vercel project '{project.get('name')}' to {owner}/{repo} on Vercel first.", status=409,
            )
        if actual != expected:
            raise VercelError(
                f"The Vercel project is connected to {actual}, not {owner}/{repo}. Link the matching project.", status=409,
            )
        if link.get("repoId") is None:
            raise VercelError("Vercel did not report a repository id for this project.", status=502)
        github = self.github(token)
        try:
            branch = str(link.get("productionBranch") or github.default_branch(owner, repo))
            config = github.file(owner, repo, "vercel.json", branch)
        except VercelGitHubError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        record = {
            "project_id": str(project.get("id") or project_id),
            "project_name": str(project.get("name") or ""),
            "repo_id": str(link["repoId"]),
            "team_id": connection["team_id"],
            "team_slug": connection["team_slug"],
            "branch": branch,
            "automatic_deployments": not disabled(config["content"] if config else None),
            "linked_at": datetime.now(UTC).isoformat(),
        }
        self.hosting.write(repo, record)
        self.store.clear_deployment(repo)
        return self.hosting_view(repo)

    def unlink(self, repo: str) -> dict[str, Any]:
        self.hosting.delete(repo)
        self.store.clear_deployment(repo)
        return self.hosting_view(repo)

    def prepare(self, repo: str) -> dict[str, Any]:
        record = self.hosting.read(repo)
        if record is None:
            raise VercelError("This project is not linked to Vercel hosting.", status=404)
        owner, token = self._github_credentials()
        github = self.github(token)
        changed: list[str] = []
        try:
            default_branch = github.default_branch(owner, repo)
            branch = record.get("branch") or default_branch
            config = github.file(owner, repo, "vercel.json", branch)
            # Remove the image workflow first: it runs on the GitHub default branch, and a push runs the workflows
            # present in the pushed commit, so the later vercel.json commit cannot start an unused image build.
            workflow = github.file(owner, repo, FACTORY_IMAGE_WORKFLOW, default_branch)
            if workflow is not None:
                github.delete_file(
                    owner, repo, FACTORY_IMAGE_WORKFLOW, default_branch,
                    "Stop unused Factory Host image builds for Vercel hosting", workflow["sha"],
                )
                changed.append(FACTORY_IMAGE_WORKFLOW)
            if config is None or not disabled(config["content"]):
                content = with_automatic_deployments_disabled(config["content"] if config else None)
                github.write_file(
                    owner, repo, "vercel.json", content, branch,
                    "Disable automatic Vercel deployments (Factory)", sha=config["sha"] if config else None,
                )
                changed.append("vercel.json")
        except VercelGitHubError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        record["automatic_deployments"] = False
        record["branch"] = branch
        self.hosting.write(repo, record)
        view = self.hosting_view(repo)
        view["changed"] = changed
        return view

    def recent_commits(self, repo: str) -> dict[str, Any]:
        owner, token = self._github_credentials()
        github = self.github(token)
        try:
            record = self.hosting.read(repo)
            branch = (record or {}).get("branch") or github.default_branch(owner, repo)
            return {"branch": branch, "commits": github.commits(owner, repo, branch)}
        except VercelGitHubError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None

    def deploy(self, repo: str, commit: str | None = None) -> dict[str, Any]:
        record = self.hosting.read(repo)
        if record is None:
            raise VercelError("This project is not linked to Vercel hosting.", status=404)
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        owner, token = self._github_credentials()
        github = self.github(token)
        branch = record.get("branch") or "main"
        try:
            commits = github.commits(owner, repo, branch, limit=1)
            try:
                requested = valid_commit(commit) if commit else (commits[0]["sha"] if commits else None)
            except VercelRecordError as exc:
                raise VercelError(str(exc), status=400) from None
            if requested is None:
                raise VercelError("The default branch has no commit to deploy.", status=400)
            if github.commit(owner, repo, requested) is None:
                raise VercelError(f"Commit {requested[:12]} was not found in {owner}/{repo}.", status=400)
            config = github.file(owner, repo, "vercel.json", branch)
        except VercelGitHubError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        if not disabled(config["content"] if config else None):
            record["automatic_deployments"] = True
            self.hosting.write(repo, record)
            raise VercelError(
                "Automatic Git deployments are on, so every push would also build. Prepare the repository first.",
                status=409,
            )
        api = VercelApi(self._access_token(), team_id=record.get("team_id"), transport=self.transport)
        try:
            created = api.create_deployment(
                project={"id": record["project_id"], "name": record["project_name"]},
                commit=requested, branch=branch, repo_id=str(record.get("repo_id") or self._repo_id(record)),
            )
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        self.store.save_deployment(repo, {
            "id": created.get("id"), "project_id": record["project_id"], "commit": requested,
            "url": created.get("url"), "state": created.get("readyState"),
            "target": created.get("target"), "error": created.get("errorMessage"),
        })
        return self.hosting_view(repo)

    def refresh_deployment(self, repo: str) -> dict[str, Any]:
        latest = self.store.latest_deployment(repo)
        if latest is None or not latest.get("deployment_id"):
            return self.hosting_view(repo)
        api = VercelApi(self._access_token(), team_id=self._team_for(repo), transport=self.transport)
        try:
            deployment = api.deployment(str(latest["deployment_id"]))
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        self.store.save_deployment(repo, {
            "id": deployment.get("id") or latest["deployment_id"],
            "project_id": latest.get("project_id"),
            "commit": ((deployment.get("gitSource") or {}).get("sha")) or latest.get("commit_sha"),
            "url": deployment.get("url") or latest.get("url"),
            "state": deployment.get("readyState") or latest.get("state"),
            "target": deployment.get("target"),
            "error": deployment.get("errorMessage"),
        })
        return self.hosting_view(repo)

    def cancel_deployment(self, repo: str) -> dict[str, Any]:
        latest = self.store.latest_deployment(repo)
        if latest is None or not latest.get("deployment_id"):
            raise VercelError("There is no Vercel deployment to cancel.", status=404)
        api = VercelApi(self._access_token(), team_id=self._team_for(repo), transport=self.transport)
        try:
            deployment = api.cancel_deployment(str(latest["deployment_id"]))
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        self.store.save_deployment(repo, {
            **{key: latest.get(key) for key in ("project_id", "url", "target")},
            "commit": latest.get("commit_sha"),
            "id": latest["deployment_id"], "state": deployment.get("readyState") or "CANCELED",
            "error": deployment.get("errorMessage"),
        })
        return self.hosting_view(repo)

    # ---- internals --------------------------------------------------------------------------------

    def access_token(self) -> str:
        """The current token for a separate read-only integration; never returned to a browser."""
        return self._access_token()

    def _access_token(self) -> str:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401, code="not_connected")
        if connection["expires_at"] > self.clock() + 60:
            return connection["access_token"]
        if not connection["refresh_token"]:
            raise VercelError("Vercel sign-in expired. Reconnect in Settings.", status=401, code="expired")
        try:
            status, body = self.device.refresh(connection["refresh_token"])
        except VercelAuthError as exc:
            raise VercelError(str(exc), status=502) from None
        if status != 200 or not isinstance(body.get("access_token"), str):
            raise VercelError("Vercel sign-in expired. Reconnect in Settings.", status=401, code="expired")
        self.store.set_tokens(
            str(body["access_token"]), body.get("refresh_token") or connection["refresh_token"],
            self.clock() + int(body.get("expires_in") or 3600),
        )
        return str(body["access_token"])

    def _api(self, connection: dict[str, Any] | None = None) -> VercelApi:
        connection = connection or self.store.connection()
        return VercelApi(
            self._access_token(), team_id=connection["team_id"] if connection else None, transport=self.transport,
        )

    def _github_credentials(self) -> tuple[str, str]:
        owner, token = self.owner_token()
        if not owner or not token:
            raise VercelError("GitHub access is not configured.", status=503)
        return owner, token

    def _team_for(self, repo: str) -> str | None:
        record = self.hosting.read(repo)
        return record.get("team_id") if record else None

    def _repo_id(self, record: dict[str, Any]) -> str:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401)
        api = VercelApi(self._access_token(), team_id=record.get("team_id"), transport=self.transport)
        try:
            project = api.project(record["project_id"])
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        link = project.get("link") if isinstance(project.get("link"), dict) else {}
        repo_id = link.get("repoId")
        if repo_id is None:
            raise VercelError("Vercel no longer reports this project's repository. Relink it.", status=409)
        return str(repo_id)
