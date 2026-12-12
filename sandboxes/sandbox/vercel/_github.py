"""GitHub file operations used to prepare a repository for Vercel Hosting.

Vercel's documented way to stop Git pushes from building is ``git.deploymentEnabled: false`` in
``vercel.json``. The Factory writes that file and removes its own now-unused Factory Host image workflow
(ADR 0177) in one explicit preparation step, so every later push stays out of Vercel's build queue.
"""

from __future__ import annotations

import base64
import json
import urllib.parse
from typing import Any

from sandbox.github import GitHubClient, GitHubError

VERCEL_CONFIG_PATH = "vercel.json"
FACTORY_IMAGE_WORKFLOW = ".github/workflows/factory-image.yml"


class VercelGitHubError(RuntimeError):
    """A GitHub read or write needed by Vercel Hosting failed."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


def disabled(content: bytes | None) -> bool:
    """Whether ``vercel.json`` turns off every automatic Git deployment."""
    if not content:
        return False
    try:
        data = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    git = data.get("git") if isinstance(data, dict) else None
    return isinstance(git, dict) and git.get("deploymentEnabled") is False


def with_automatic_deployments_disabled(content: bytes | None) -> bytes:
    """Merge the setting into an existing ``vercel.json``, preserving every other key."""
    if content:
        try:
            data = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise VercelGitHubError("The repository's vercel.json is not valid JSON; fix it before preparing.") from exc
        if not isinstance(data, dict):
            raise VercelGitHubError("The repository's vercel.json must contain a JSON object.")
    else:
        data = {"$schema": "https://openapi.vercel.sh/vercel.json"}
    git = data.get("git")
    if not isinstance(git, dict):
        git = {}
    git["deploymentEnabled"] = False
    data["git"] = git
    return (json.dumps(data, indent=2) + "\n").encode("utf-8")


def _quote(value: str) -> str:
    return urllib.parse.quote(value, safe="")


class GitHubRepoFiles:
    def __init__(self, token: str, client: GitHubClient | None = None):
        self.token = token
        self.client = client or GitHubClient(token, user_agent="software-factory-vercel")

    def _call(self, method: str, path: str, *, payload: dict[str, Any] | None = None,
              params: dict[str, Any] | None = None, accepted: tuple[int, ...] = (200, 201, 204)
              ) -> tuple[int, dict[str, Any]]:
        try:
            response = self.client.send(method, path, json=payload, params=params)
        except GitHubError as exc:
            raise VercelGitHubError(f"GitHub request failed ({type(exc).__name__}).") from None
        body: dict[str, Any]
        try:
            body = response.json() if response.body else {}
        except (ValueError, UnicodeDecodeError):
            body = {"message": response.text()[:300]}
        if response.status not in accepted:
            message = str(body.get("message") or f"HTTP {response.status}")[:300]
            raise VercelGitHubError(f"GitHub request failed: {message}", status=response.status)
        return response.status, body if isinstance(body, dict) else {"value": body}

    def default_branch(self, owner: str, repo: str) -> str:
        _, body = self._call("GET", f"/repos/{_quote(owner)}/{_quote(repo)}")
        branch = body.get("default_branch")
        if not isinstance(branch, str) or not branch:
            raise VercelGitHubError("GitHub reported no default branch for this repository.")
        return branch

    def file(self, owner: str, repo: str, path: str, ref: str) -> dict[str, Any] | None:
        status, body = self._call(
            "GET", f"/repos/{_quote(owner)}/{_quote(repo)}/contents/{urllib.parse.quote(path, safe='/')}",
            params={"ref": ref}, accepted=(200, 404),
        )
        if status == 404:
            return None
        try:
            content = base64.b64decode(str(body.get("content") or ""), validate=False)
        except ValueError:
            raise VercelGitHubError(f"GitHub returned an unreadable {path}.") from None
        return {"sha": str(body.get("sha") or ""), "content": content}

    def commits(self, owner: str, repo: str, branch: str, limit: int = 20) -> list[dict[str, Any]]:
        _, body = self._call(
            "GET", f"/repos/{_quote(owner)}/{_quote(repo)}/commits",
            params={"sha": branch, "per_page": str(min(max(limit, 1), 100))},
        )
        rows = body if isinstance(body, list) else []
        return [
            {
                "sha": str(row.get("sha") or ""),
                "message": str((row.get("commit") or {}).get("message") or "").splitlines()[0][:200],
                "author": str(((row.get("commit") or {}).get("author") or {}).get("name") or ""),
                "date": str(((row.get("commit") or {}).get("author") or {}).get("date") or ""),
            }
            for row in rows
            if isinstance(row, dict) and row.get("sha")
        ]

    def commit(self, owner: str, repo: str, sha: str) -> dict[str, Any] | None:
        status, body = self._call(
            "GET", f"/repos/{_quote(owner)}/{_quote(repo)}/commits/{_quote(sha)}", accepted=(200, 404, 422),
        )
        if status != 200:
            return None
        return {
            "sha": str(body.get("sha") or sha),
            "message": str((body.get("commit") or {}).get("message") or "").splitlines()[0][:200],
        }

    def write_file(self, owner: str, repo: str, path: str, content: bytes, branch: str,
                   message: str, sha: str | None = None) -> None:
        payload: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(content).decode("ascii"),
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha
        self._call(
            "PUT", f"/repos/{_quote(owner)}/{_quote(repo)}/contents/{urllib.parse.quote(path, safe='/')}",
            payload=payload,
        )

    def delete_file(self, owner: str, repo: str, path: str, branch: str, message: str, sha: str) -> None:
        self._call(
            "DELETE", f"/repos/{_quote(owner)}/{_quote(repo)}/contents/{urllib.parse.quote(path, safe='/')}",
            payload={"message": message, "branch": branch, "sha": sha},
        )
