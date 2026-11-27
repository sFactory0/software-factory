"""GitHub repository identity and default-branch revision lookup for project registration."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ProjectGitHubError(RuntimeError):
    """GitHub could not confirm a project repository or its default branch."""


@dataclass(frozen=True)
class RemoteProjectRevision:
    default_branch: str | None
    commit_sha: str | None


def github_api_request(method: str, path: str, token: str) -> tuple[int, dict[str, Any]]:
    url = "https://api.github.com" + path
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "software-factory-project-registry"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"message": raw[:500]}
    except (OSError, ValueError) as exc:
        raise ProjectGitHubError(f"GitHub request failed: {type(exc).__name__}") from exc


def get_default_branch_revision(owner: str, repo: str, token: str,
                                request: Callable[..., tuple[int, dict[str, Any]]] | None = None
                                ) -> RemoteProjectRevision:
    call = request or github_api_request
    owner_q = urllib.parse.quote(owner, safe="")
    repo_q = urllib.parse.quote(repo, safe="")
    status, data = call("GET", f"/repos/{owner_q}/{repo_q}", token)
    if status != 200:
        message = data.get("message", f"HTTP {status}")
        raise ProjectGitHubError(f"Cannot inspect GitHub repository {owner}/{repo}: {message}")
    branch = data.get("default_branch")
    if not isinstance(branch, str) or not branch:
        return RemoteProjectRevision(None, None)
    branch_q = urllib.parse.quote(branch, safe="")
    status, commit = call("GET", f"/repos/{owner_q}/{repo_q}/commits/{branch_q}", token)
    if status == 404:
        return RemoteProjectRevision(branch, None)
    if status != 200 or not isinstance(commit.get("sha"), str):
        message = commit.get("message", f"HTTP {status}")
        raise ProjectGitHubError(f"Cannot read {owner}/{repo}'s default branch revision: {message}")
    return RemoteProjectRevision(branch, commit["sha"])
