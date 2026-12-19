"""Saved Factory commit comparisons for sandbox and snapshot cards.

Reads return only the last saved snapshot per section and never contact GitHub. An explicit
refresh fetches one Latest Main Commit and compares each distinct creation hash once.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from sandbox.apps._models import utc_now_iso
from sandbox.provenance import FACTORY_REPOSITORY_NAME, normalize_factory_commit
from sandbox.provider_snapshots import ProviderSnapshotStore, Snapshot, SnapshotService

DATASET = "sandbox-commit-status"
SECTIONS = ("sandboxes", "snapshots")
GITHUB_API = "https://api.github.com"
ORG_RE = re.compile(r"[A-Za-z0-9_-]+")
CompareState = Literal["up_to_date", "behind", "ahead", "diverged", "unavailable"]
_STATE_BY_GITHUB_STATUS = {
    "identical": "up_to_date", "ahead": "behind", "behind": "ahead", "diverged": "diverged",
}


class CommitStatusNotConfigured(RuntimeError):
    """No configured GitHub organization names the Factory repository."""


class CommitLookupError(RuntimeError):
    """GitHub could not produce a usable commit comparison."""


class _NotFound(Exception):
    pass


class CommitDetails(BaseModel):
    sha: str
    short: str
    message: str
    committed_at: str
    url: str


class RevisionComparison(BaseModel):
    state: CompareState
    behind_main: int = 0
    ahead_of_main: int = 0
    commit: CommitDetails | None = None
    error: str | None = None


class SavedCommitStatus(BaseModel):
    repository: str
    main: CommitDetails
    revisions: dict[str, RevisionComparison] = Field(default_factory=dict)


def configured_repository() -> str | None:
    """Returns the Factory repository for this Factory Host, or None when its organization is unset."""
    from sandbox.config import resolve_factory_credentials
    from sandbox.env_store import resolve_gh_org

    try:
        extra = resolve_factory_credentials(mutate_environ=False).extra_env
    except Exception:
        extra = {}
    org = (resolve_gh_org(extra=extra) or "").strip()
    return f"{org}/{FACTORY_REPOSITORY_NAME}" if ORG_RE.fullmatch(org) else None


def configured_token() -> str | None:
    """Returns the configured GitHub token for an explicit refresh, or None for anonymous access."""
    from sandbox.config import resolve_factory_credentials
    from sandbox.env_store import resolve_gh_token

    try:
        extra = resolve_factory_credentials(mutate_environ=False).extra_env
        return resolve_gh_token(extra=extra)
    except Exception:
        return None


def _details(data: dict[str, Any], repository: str) -> CommitDetails:
    try:
        sha = str(data["sha"])
        message = str(data["commit"]["message"]).splitlines()[0] if str(data["commit"]["message"]) else ""
        return CommitDetails(
            sha=sha, short=sha[:7], message=message,
            committed_at=str(data["commit"]["committer"]["date"]),
            url=str(data.get("html_url") or f"https://github.com/{repository}/commit/{sha}"),
        )
    except (KeyError, TypeError, ValueError):
        raise CommitLookupError("GitHub returned an unexpected commit shape.") from None


def _get_json(client: httpx.Client, path: str) -> dict[str, Any]:
    try:
        response = client.get(path)
    except httpx.HTTPError as exc:
        raise CommitLookupError(f"GitHub could not be reached ({type(exc).__name__}).") from None
    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError:
            raise CommitLookupError("GitHub returned an unreadable response.") from None
        if isinstance(data, dict):
            return data
        raise CommitLookupError("GitHub returned an unexpected response.")
    if response.status_code in (404, 422):
        raise _NotFound
    limited = response.status_code == 429 or (
        response.status_code == 403
        and (response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers)
    )
    if limited:
        raise CommitLookupError("GitHub rate limit reached.")
    if response.status_code in (401, 403):
        raise CommitLookupError(f"GitHub refused the request (HTTP {response.status_code}).")
    raise CommitLookupError(f"GitHub returned HTTP {response.status_code}.")


def _comparison(data: dict[str, Any], repository: str) -> RevisionComparison:
    try:
        state = _STATE_BY_GITHUB_STATUS[str(data["status"])]
        return RevisionComparison(
            state=state,
            behind_main=int(data["ahead_by"]),
            ahead_of_main=int(data["behind_by"]),
            commit=_details(data["base_commit"], repository),
        )
    except (KeyError, TypeError, ValueError):
        raise CommitLookupError("GitHub returned an unexpected comparison.") from None


def _empty_view(section: str, *, configured: bool, repository: str | None = None) -> dict[str, Any]:
    return {
        "section": section, "configured": configured, "available": False, "repository": repository,
        "checked_at": None, "attempted_at": None, "error": None, "main": None, "revisions": {},
    }


class CommitStatusService:
    """Reads saved per-section status and performs one explicit GitHub comparison."""

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        *,
        repository: Callable[[], str | None] = configured_repository,
        token: Callable[[], str | None] = configured_token,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], str] = utc_now_iso,
    ):
        self.snapshots = snapshots
        self.repository = repository
        self.token = token
        self.transport = transport
        self.clock = clock

    @staticmethod
    def _validate_section(section: str) -> str:
        if section not in SECTIONS:
            raise ValueError(f"Unknown commit status section '{section}'.")
        return section

    @staticmethod
    def _scope(section: str, repository: str) -> str:
        return f"{section}|{repository}"

    def _saved(self, section: str, repository: str) -> Snapshot:
        return SnapshotService(
            self.snapshots, DATASET, lambda _scope: {}, clock=self.clock,
        ).read(self._scope(section, repository))

    def _view(self, section: str, repository: str, saved: Snapshot) -> dict[str, Any]:
        data: SavedCommitStatus | None = None
        if saved.available and isinstance(saved.data, dict):
            try:
                data = SavedCommitStatus.model_validate(saved.data)
            except Exception:
                data = None
        error = saved.error
        if saved.available and data is None and error is None:
            error = "The saved commit status is unreadable. Refresh commit status."
        return {
            "section": section,
            "configured": True,
            "available": data is not None,
            "repository": repository,
            "checked_at": saved.refreshed_at,
            "attempted_at": saved.attempted_at,
            "error": error,
            "main": data.main.model_dump() if data is not None else None,
            "revisions": {
                key: value.model_dump() for key, value in data.revisions.items()
            } if data is not None else {},
        }

    def read_section(self, section: str) -> dict[str, Any]:
        section = self._validate_section(section)
        repository = self.repository()
        if not repository:
            return _empty_view(section, configured=False)
        return self._view(section, repository, self._saved(section, repository))

    def read_all(self) -> dict[str, dict[str, Any]]:
        return {section: self.read_section(section) for section in SECTIONS}

    def refresh(self, section: str, revisions: Iterable[str]) -> dict[str, Any]:
        section = self._validate_section(section)
        repository = self.repository()
        if not repository:
            raise CommitStatusNotConfigured(
                "The GitHub organization is not configured. Set it under GitHub access in Factory Settings > Connections."
            )
        distinct = tuple(dict.fromkeys(
            commit for raw in revisions if (commit := normalize_factory_commit(raw)) is not None
        ))
        service = SnapshotService(
            self.snapshots,
            DATASET,
            lambda _scope: self._fetch(repository, distinct),
            clock=self.clock,
        )
        saved = service.refresh(self._scope(section, repository))
        return self._view(section, repository, saved)

    def _fetch(self, repository: str, revisions: tuple[str, ...]) -> dict[str, Any]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "factory-dashboard",
        }
        token = (self.token() or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with httpx.Client(base_url=GITHUB_API, headers=headers, timeout=10.0, transport=self.transport) as client:
            try:
                main = _details(
                    _get_json(client, f"/repos/{repository}/commits/main"), repository,
                )
            except _NotFound:
                raise CommitLookupError(
                    "GitHub repository or its main branch was not found (it may be private)."
                ) from None
            comparisons: dict[str, RevisionComparison] = {}
            for revision in revisions:
                try:
                    raw = _get_json(client, f"/repos/{repository}/compare/{revision}...{main.sha}")
                except _NotFound:
                    comparisons[revision] = RevisionComparison(
                        state="unavailable", error="Commit not found on GitHub.",
                    )
                    continue
                comparisons[revision] = _comparison(raw, repository)
        return SavedCommitStatus(
            repository=repository, main=main, revisions=comparisons,
        ).model_dump()
