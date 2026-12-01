"""Saved Commit Comparison: operator-requested GitHub lookups kept in one JSON file.

GitHub is contacted only by ``CommitComparisons.refresh``. ``current`` reads the saved
result and never touches the network. The file lives beside the deployment SQLite
database but is deliberately outside it: it is disposable derived data, so it stays out
of the deployment ledger's backup, export, and recovery guarantees.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from concurrent.futures import Future
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Mapping

import httpx
from pydantic import BaseModel

from ._sqlite import deployment_root

GITHUB_API = "https://api.github.com"
CACHE_FILE = "commit-comparison.json"
ORG_RE = re.compile(r"[A-Za-z0-9_-]+")
LIVE_LABEL_RE = re.compile(r"([0-9a-fA-F]{4,40})(\*?)")
STATE_BY_GITHUB_STATUS = {"identical": "up_to_date", "ahead": "behind", "behind": "ahead", "diverged": "diverged"}

FailureReason = Literal[
    "rate_limited", "unreachable", "repository_not_found", "forbidden", "github_error",
    "commit_not_found", "no_live_commit", "invalid_live_commit",
]


class CommitLookupNotConfigured(RuntimeError):
    """GH_ORG_NAME is missing or invalid, so the repository cannot be named."""


class LookupFailure(BaseModel):
    reason: FailureReason
    message: str
    at: str
    reset_at: str | None = None


class CommitDetails(BaseModel):
    sha: str
    short: str
    message: str
    committed_at: str
    url: str


class DeployedSide(BaseModel):
    requested: str | None = None
    dirty: bool = False
    commit: CommitDetails | None = None
    failure: LookupFailure | None = None


class Comparison(BaseModel):
    state: Literal["up_to_date", "behind", "diverged", "ahead"]
    deployed_sha: str
    main_sha: str
    behind_main: int
    ahead_of_main: int


class CommitComparison(BaseModel):
    repository: str | None = None
    configured: bool = True
    last_success_at: str | None = None
    last_attempt_at: str | None = None
    last_failure: LookupFailure | None = None
    main: CommitDetails | None = None
    deployed: DeployedSide | None = None
    comparison: Comparison | None = None


class _Failure(Exception):
    def __init__(self, reason: FailureReason, message: str, reset_at: str | None = None):
        super().__init__(message)
        self.reason, self.message, self.reset_at = reason, message, reset_at

    def model(self, at: str) -> LookupFailure:
        return LookupFailure(reason=self.reason, message=self.message, at=at, reset_at=self.reset_at)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _repository(env: Mapping[str, str]) -> str | None:
    org = (env.get("GH_ORG_NAME") or "").strip()
    return f"{org}/software-factory" if ORG_RE.fullmatch(org) else None


def _rate_limit_reset(response: httpx.Response) -> str | None:
    retry_after = response.headers.get("retry-after", "")
    if retry_after.isdigit():
        return _iso(_now() + timedelta(seconds=int(retry_after)))
    reset = response.headers.get("x-ratelimit-reset", "")
    return _iso(datetime.fromtimestamp(int(reset), tz=timezone.utc)) if reset.isdigit() else None


def _get_json(client: httpx.Client, path: str, *, missing: FailureReason) -> dict:
    try:
        response = client.get(path)
    except httpx.HTTPError as exc:
        raise _Failure("unreachable", f"GitHub could not be reached ({type(exc).__name__}).") from None
    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError:
            raise _Failure("github_error", "GitHub returned an unreadable response.") from None
        if isinstance(data, dict):
            return data
        raise _Failure("github_error", "GitHub returned an unexpected response.")
    limited = response.status_code == 429 or (
        response.status_code == 403 and (response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers)
    )
    if limited:
        raise _Failure("rate_limited", "GitHub rate limit reached.", _rate_limit_reset(response))
    if response.status_code in (404, 422):
        raise _Failure(missing, {
            "repository_not_found": "GitHub repository or its main branch was not found (it may be private).",
            "commit_not_found": "The commit was not found on GitHub.",
        }.get(missing, "Not found on GitHub."))
    if response.status_code in (401, 403):
        raise _Failure("forbidden", f"GitHub refused the request (HTTP {response.status_code}).")
    raise _Failure("github_error", f"GitHub returned HTTP {response.status_code}.")


def _details(data: dict) -> CommitDetails:
    try:
        sha = str(data["sha"])
        return CommitDetails(
            sha=sha, short=sha[:7], message=str(data["commit"]["message"]),
            committed_at=str(data["commit"]["committer"]["date"]), url=str(data["html_url"]),
        )
    except (KeyError, TypeError):
        raise _Failure("github_error", "GitHub returned an unexpected commit shape.") from None


def _lookup_deployed(client: httpx.Client, repo: str, live_commit: str | None, main_sha: str, now: str):
    label = (live_commit or "").strip()
    if not label:
        failure = _Failure("no_live_commit", "The running Factory Dashboard did not report a commit.")
        return DeployedSide(failure=failure.model(now)), None
    parsed = LIVE_LABEL_RE.fullmatch(label)
    if not parsed:
        failure = _Failure("invalid_live_commit", f"'{label}' is not a commit hash.")
        return DeployedSide(requested=label, failure=failure.model(now)), None
    clean, dirty = parsed.group(1).lower(), bool(parsed.group(2))
    try:
        data = _get_json(client, f"/repos/{repo}/compare/{clean}...{main_sha}", missing="commit_not_found")
        status = STATE_BY_GITHUB_STATUS[data["status"]]
        comparison = Comparison(
            state=status, deployed_sha=str(data["base_commit"]["sha"]), main_sha=main_sha,
            behind_main=int(data["ahead_by"]), ahead_of_main=int(data["behind_by"]),
        )
        commit = _details(data["base_commit"])
    except (KeyError, TypeError, ValueError):
        raise _Failure("github_error", "GitHub returned an unexpected comparison.") from None
    except _Failure as failure:
        if failure.reason != "commit_not_found":
            raise
        return DeployedSide(requested=label, dirty=dirty, failure=failure.model(now)), None
    return DeployedSide(requested=label, dirty=dirty, commit=commit), comparison


class CommitComparisons:
    """Reads and refreshes the saved Commit Comparison. Overlapping refreshes share one lookup."""

    def __init__(self, root: str | Path | None = None, env: Mapping[str, str] | None = None,
                 transport: httpx.BaseTransport | None = None):
        self._root, self._env, self._transport = root, env, transport
        self._guard = threading.Lock()
        self._flight: Future | None = None

    def _environment(self) -> Mapping[str, str]:
        return os.environ if self._env is None else self._env

    def _path(self) -> Path:
        return deployment_root(self._root) / CACHE_FILE

    def _saved(self, repo: str | None) -> CommitComparison | None:
        try:
            saved = CommitComparison.model_validate_json(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return saved if saved.repository == repo else None

    def _save(self, record: CommitComparison) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".commit-comparison-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(record.model_dump_json(indent=2))
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def current(self) -> CommitComparison:
        repo = _repository(self._environment())
        if repo is None:
            return CommitComparison(configured=False)
        return self._saved(repo) or CommitComparison(repository=repo)

    def refresh(self, live_commit: str | None) -> CommitComparison:
        with self._guard:
            flight = self._flight
            leader = flight is None
            if leader:
                flight = self._flight = Future()
        if not leader:
            return flight.result()
        try:
            result = self._lookup(live_commit)
        except BaseException as exc:
            with self._guard:
                self._flight = None
            flight.set_exception(exc)
            raise
        with self._guard:
            self._flight = None
        flight.set_result(result)
        return result

    def _lookup(self, live_commit: str | None) -> CommitComparison:
        repo = _repository(self._environment())
        if repo is None:
            raise CommitLookupNotConfigured("GH_ORG_NAME is not configured for the Deployment Backend API.")
        now = _iso(_now())
        headers = {
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "factory-deployment-backend",
        }
        try:
            with httpx.Client(base_url=GITHUB_API, headers=headers, timeout=10.0, transport=self._transport) as client:
                main = _details(_get_json(client, f"/repos/{repo}/commits/main", missing="repository_not_found"))
                deployed, comparison = _lookup_deployed(client, repo, live_commit, main.sha, now)
        except _Failure as failure:
            base = self._saved(repo) or CommitComparison(repository=repo)
            record = base.model_copy(update={"last_attempt_at": now, "last_failure": failure.model(now)})
        else:
            record = CommitComparison(
                repository=repo, last_success_at=now, last_attempt_at=now,
                main=main, deployed=deployed, comparison=comparison,
            )
        self._save(record)
        return record
