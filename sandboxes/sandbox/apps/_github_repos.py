"""GitHub repository catalog normalization, REST fetching, and cache schema."""

from __future__ import annotations

import re
from typing import Any
import urllib.parse

from pydantic import BaseModel, Field

from sandbox.github import GitHubClient, GitHubError, Transport

EXCLUDED_INFRA_REPOS: frozenset[str] = frozenset({"config", "env-store", "caddy-store"})
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_GITHUB_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/?#\s]+)/([^/?#\s]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


class CachedGitHubRepo(BaseModel):
    """Cached metadata for a GitHub repository in the Repository Catalog Cache."""

    full_name: str
    name: str
    owner: str
    private: bool = False
    default_branch: str = "main"
    description: str | None = None
    updated_at: str | None = None
    html_url: str | None = None


class RepositoryCatalogCache(BaseModel):
    """Persisted Repository Catalog Cache stored in SQLite state."""

    org: str | None = None
    refreshed_at: str | None = None
    repos: list[CachedGitHubRepo] = Field(default_factory=list)


def normalize_repo_spec(
    raw_repo: str, default_org: str | None = None
) -> tuple[str, str, str]:
    """Normalizes a repo name, owner/repo slug, or GitHub URL to (full_name, owner, name)."""
    cleaned = raw_repo.strip().rstrip("/")
    if not cleaned:
        raise ValueError("Repository specifier must not be empty.")

    url_match = _GITHUB_URL_RE.match(cleaned)
    if url_match:
        owner, name = url_match.group(1), url_match.group(2)
    elif "/" in cleaned:
        parts = cleaned.split("/")
        if len(parts) != 2:
            raise ValueError(
                f"Invalid repository specifier '{raw_repo}'; expected 'owner/repo'."
            )
        owner, name = parts[0].strip(), parts[1].strip()
    else:
        org = (default_org or "").strip()
        if not org:
            from sandbox import host_config

            if host_config.on_factory_host():
                raise ValueError(
                    f"Repository '{raw_repo}' has no owner prefix and no GitHub organization is connected. "
                    f"Specify owner/repo (e.g. owner/{raw_repo}) or connect a GitHub Organization in "
                    "Factory Settings → Connections."
                )
            raise ValueError(
                f"Repository '{raw_repo}' has no owner prefix and GH_ORG_NAME is not configured."
            )
        owner, name = org, cleaned

    if name.lower().endswith(".git"):
        name = name[:-4]
    if not _OWNER_RE.match(owner) or not _REPO_RE.match(name) or set(name) <= {"."}:
        raise ValueError(f"Invalid GitHub repository '{raw_repo}'.")
    return f"{owner}/{name}", owner, name


def _github_get_json(
    url: str,
    token: str,
    *,
    timeout: float = 20.0,
    transport: Transport | None = None,
) -> tuple[int, Any, dict[str, str]]:
    client = GitHubClient(
        token,
        user_agent="software-factory-control-plane",
        timeout=timeout,
        transport=transport,
    )
    response = client.send("GET", url)
    try:
        body = response.json() if response.body else None
    except (ValueError, UnicodeDecodeError):
        body = {"message": response.text()}
    return response.status, body, dict(response.headers)


def _resolve_repo_list_endpoint(
    org: str,
    token: str,
    *,
    timeout: float,
    transport: Transport | None = None,
) -> tuple[str, bool]:
    """Resolves the paginated GitHub API URL for org or user repositories."""
    encoded_org = urllib.parse.quote(org, safe="")
    u_status, u_body, _ = _github_get_json(
        f"https://api.github.com/users/{encoded_org}",
        token,
        timeout=timeout,
        transport=transport,
    )
    if (
        u_status == 200
        and isinstance(u_body, dict)
        and u_body.get("type") == "Organization"
    ):
        return (
            f"https://api.github.com/orgs/{encoded_org}/repos?per_page=100&sort=updated&type=all",
            False,
        )
    if u_status not in (200, 404):
        msg = (
            u_body.get("message", f"HTTP {u_status}")
            if isinstance(u_body, dict)
            else str(u_body)
        )
        raise RuntimeError(f"Failed inspecting GitHub owner '{org}': {msg}")

    me_status, me_body, _ = _github_get_json(
        "https://api.github.com/user",
        token,
        timeout=timeout,
        transport=transport,
    )
    if (
        me_status == 200
        and isinstance(me_body, dict)
        and str(me_body.get("login", "")).casefold() == org.casefold()
    ):
        return (
            "https://api.github.com/user/repos?affiliation=owner&per_page=100&sort=updated",
            False,
        )
    if u_status == 404:
        raise RuntimeError(f"GitHub organization or user '{org}' was not found.")
    return (
        f"https://api.github.com/users/{encoded_org}/repos?per_page=100&sort=updated&type=owner",
        True,
    )


def fetch_github_org_repos(
    org: str,
    token: str,
    *,
    timeout: float = 20.0,
    max_pages: int = 10,
    transport: Transport | None = None,
) -> list[CachedGitHubRepo]:
    """Fetches non-archived repositories for org (excluding infra vault repos)."""
    clean_org = org.strip()
    clean_token = token.strip()
    if not clean_org:
        raise ValueError("GH_ORG_NAME is not configured.")
    if not clean_token:
        raise ValueError("GH_TOKEN is not configured.")

    next_url, filter_owner = _resolve_repo_list_endpoint(
        clean_org, clean_token, timeout=timeout, transport=transport
    )
    repos: list[CachedGitHubRepo] = []
    seen: set[str] = set()
    client = GitHubClient(
        clean_token,
        user_agent="software-factory-control-plane",
        timeout=timeout,
        transport=transport,
    )

    try:
        for response in client.paged(next_url, max_pages=max_pages):
            body = response.json()
            if not isinstance(body, list):
                raise RuntimeError(
                    f"Failed listing GitHub repositories for '{clean_org}': HTTP {response.status}"
                )
            for item in body:
                if not isinstance(item, dict) or item.get("archived"):
                    continue
                name = str(item.get("name") or "").strip()
                if not name or name.lower() in EXCLUDED_INFRA_REPOS:
                    continue
                owner_obj = item.get("owner") or {}
                owner_login = str(owner_obj.get("login") or clean_org).strip()
                if filter_owner and owner_login.casefold() != clean_org.casefold():
                    continue
                full_name = str(
                    item.get("full_name") or f"{owner_login}/{name}"
                ).strip()
                if full_name.lower() in seen:
                    continue
                seen.add(full_name.lower())
                repos.append(
                    CachedGitHubRepo(
                        full_name=full_name,
                        name=name,
                        owner=owner_login,
                        private=bool(item.get("private", False)),
                        default_branch=str(item.get("default_branch") or "main"),
                        description=(
                            str(item["description"]).strip()
                            if item.get("description")
                            else None
                        ),
                        updated_at=(
                            str(item["updated_at"]) if item.get("updated_at") else None
                        ),
                        html_url=(
                            str(item["html_url"]) if item.get("html_url") else None
                        ),
                    )
                )
    except GitHubError as error:
        if error.response is None:
            raise
        msg = error.response.json_or_text().get("message", f"HTTP {error.status}")
        raise RuntimeError(
            f"Failed listing GitHub repositories for '{clean_org}': {msg}"
        ) from None

    repos.sort(key=lambda r: r.updated_at or "", reverse=True)
    return repos


def fetch_github_installation_repos(
    token: str,
    *,
    timeout: float = 20.0,
    max_pages: int = 10,
    transport: Transport | None = None,
) -> list[CachedGitHubRepo]:
    """Fetches the repositories an App installation can access for the Repository Catalog."""
    del max_pages, transport
    clean_token = (token or "").strip()
    if not clean_token:
        raise ValueError("GitHub is not connected.")
    from sandbox.github_app._client import GitHubAppError, list_installation_repositories

    try:
        _total, rows = list_installation_repositories(clean_token)
    except GitHubAppError as error:
        raise RuntimeError(f"Failed listing installation repositories: {error}") from None
    repos: list[CachedGitHubRepo] = []
    seen: set[str] = set()
    for item in rows:
        if not isinstance(item, dict) or item.get("archived"):
            continue
        name = str(item.get("name") or "").strip()
        if not name or name.lower() in EXCLUDED_INFRA_REPOS:
            continue
        owner_obj = item.get("owner") if isinstance(item.get("owner"), dict) else {}
        owner_login = str(owner_obj.get("login") or "").strip()
        full_name = str(item.get("full_name") or (f"{owner_login}/{name}" if owner_login else name)).strip()
        if not full_name or full_name.lower() in seen:
            continue
        seen.add(full_name.lower())
        repos.append(
            CachedGitHubRepo(
                full_name=full_name,
                name=name,
                owner=owner_login or full_name.split("/")[0],
                private=bool(item.get("private", False)),
                default_branch=str(item.get("default_branch") or "main"),
                description=str(item["description"]).strip() if item.get("description") else None,
                updated_at=str(item["updated_at"]) if item.get("updated_at") else None,
                html_url=str(item["html_url"]) if item.get("html_url") else None,
            )
        )
    repos.sort(key=lambda r: r.updated_at or "", reverse=True)
    return repos


def fetch_github_repos_for_connection(org: str, token: str) -> list[CachedGitHubRepo]:
    """Use installation repositories on a Factory Host; contributor local runs keep org listing."""
    from sandbox import host_config

    if host_config.on_factory_host():
        return fetch_github_installation_repos(token)
    return fetch_github_org_repos(org, token)
