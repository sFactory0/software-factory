"""Trusted GitHub checkout and recoverable pull-request publication for automations."""
from __future__ import annotations

import hashlib
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Any, Callable
from urllib.parse import quote

import httpx

from ._graph import build_issue_graph, repository_from_url
from ._models import Blocker, IssueDependencyGraph, IssueSnapshot, now_iso, resolve_catalog_repository

_API = "https://api.github.com"
_MARKER_PREFIX = "<!-- software-factory-automation:"
_SAFE_ERROR = "GitHub publication could not be verified; inspect the run before retrying."


class AutomationGitHub:
    """Performs bounded repository operations using the saved Factory Host GitHub connection.

    ``git_runner`` follows ``subprocess.run``'s keyword signature. ``http_transport`` is
    an httpx transport. Secrets are only supplied through a clean child-process environment.
    """

    def __init__(self, factory_store, automation_store, *, http_transport=None,
                 git_runner: Callable = subprocess.run,
                 token_resolver: Callable[[], str | None] | None = None):
        self.factory_store = factory_store
        self.automation_store = automation_store
        self._transport = http_transport
        self._git = git_runner
        self._token_resolver = token_resolver or self._saved_token
        self.deadline = float("inf")

    def _budget(self, maximum):
        remaining = self.deadline - time.time()
        if remaining <= 0:
            raise TimeoutError("Automation deadline expired")
        return min(maximum, remaining)

    def _saved_token(self) -> str | None:
        from sandbox.host_config import github_token
        return github_token()

    def _token(self) -> str:
        try:
            token = self._token_resolver()
        except Exception:
            raise ValueError("The saved Factory Host GitHub connection is unavailable") from None
        if not token or not token.strip():
            raise ValueError("A saved Factory Host GitHub connection is required")
        return token.strip()

    def _repo(self, task) -> tuple[str, str]:
        catalog = self.factory_store.get_repo_catalog()
        return resolve_catalog_repository(
            catalog,
            task.repo,
            org_error="Automation repository is outside the configured GitHub organization",
            missing_error="Automation repository is no longer in the Repository Catalog",
        )

    def _client(self):
        return httpx.Client(transport=self._transport, timeout=self._budget(25), follow_redirects=False,
                            headers={"Authorization": f"Bearer {self._token()}",
                                     "Accept": "application/vnd.github+json",
                                     "X-GitHub-Api-Version": "2022-11-28"})

    @staticmethod
    def _clean_repo(repo: str) -> str:
        return "/".join(quote(part, safe="") for part in repo.split("/", 1))

    def _api(self, method: str, path: str, **kwargs):
        try:
            with self._client() as client:
                response = client.request(method, _API + path, **kwargs)
        except Exception:
            raise RuntimeError("GitHub request failed") from None
        if not response.is_success:
            # Never forward response body or transport exception text; either can contain secrets.
            raise RuntimeError(f"GitHub request failed with HTTP {response.status_code}")
        try:
            return response.json()
        except (ValueError, json.JSONDecodeError):
            raise RuntimeError("GitHub returned an invalid response") from None

    @staticmethod
    def _git_env(token: str, home: Path, askpass: Path) -> dict[str, str]:
        # Do not inherit credential helpers, git config, tracing, or agent supplied environment.
        path = os.environ.get("PATH", "/usr/bin:/bin")
        return {"PATH": path, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                "GIT_ASKPASS": str(askpass), "GIT_TOKEN": token,
                "GIT_TRACE": "0", "GIT_TRACE_CURL": "0"}

    def _git_run(self, args: list[str], *, token: str, cwd: Path | None = None):
        with tempfile.TemporaryDirectory(prefix="factory-git-") as temp:
            root = Path(temp)
            askpass = root / "askpass"
            askpass.write_text("#!/bin/sh\ncase \"$1\" in *Username*) printf '%s\\n' x-access-token;; *) printf '%s\\n' \"$GIT_TOKEN\";; esac\n", encoding="utf-8")
            askpass.chmod(0o700)
            result = self._git(args, cwd=str(cwd) if cwd else None,
                                env=self._git_env(token, root, askpass), capture_output=True,
                                text=True, check=False, timeout=self._budget(120))
        if result.returncode:
            # stderr may include credential material from a faulty helper or remote.
            raise RuntimeError("Trusted Git operation failed")
        return (result.stdout or "").strip()

    def prepare_checkout(self, task, destination, branch) -> str:
        """Clone the catalogued repository and return the resolved base commit."""
        repo, default_branch = self._repo(task)
        selected = (branch or task.branch or default_branch).strip()
        if not selected or selected.startswith("-") or ".." in selected or not re.fullmatch(r"[A-Za-z0-9._/-]+", selected):
            raise ValueError("Invalid repository branch")
        token, dest = self._token(), Path(destination).resolve()
        if dest.exists() and any(dest.iterdir()):
            raise ValueError("Checkout destination must be empty")
        dest.mkdir(parents=True, exist_ok=True)
        remote = f"https://github.com/{repo}.git"
        self._git_run(["git", "-c", "core.hooksPath=/dev/null", "clone", "--", remote, str(dest)], token=token)
        self._git_run(["git", "-C", str(dest), "-c", "core.hooksPath=/dev/null", "fetch", "origin", selected], token=token)
        commit = self._git_run(["git", "-C", str(dest), "rev-parse", "FETCH_HEAD^{commit}"], token=token)
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise RuntimeError("GitHub did not provide a valid base commit")
        self._git_run(["git", "-C", str(dest), "-c", "core.hooksPath=/dev/null", "checkout", "-B", selected, commit], token=token)
        return commit

    def eligible_issues(self, task) -> list[dict[str, Any]]:
        """Return open labeled issues, excluding pull-request entries."""
        if not task.issue_labels:
            return []
        repo, _ = self._repo(task)
        rows = self._api("GET", f"/repos/{self._clean_repo(repo)}/issues", params={
            "state": "open", "labels": ",".join(dict.fromkeys(["ready-for-agent", *task.issue_labels])), "per_page": 100})
        return [{"number": row["number"], "title": row.get("title", ""), "body": str(row.get("body") or "")[:20000],
                 "url": row.get("html_url", ""), "labels": [x["name"] for x in row.get("labels", [])]}
                for row in rows if isinstance(row, dict) and "pull_request" not in row]

    @staticmethod
    def _issue_fingerprint(row: dict, labels: list[str]) -> str:
        spec = json.dumps({"title": row.get("title", ""), "body": row.get("body") or "",
                           "labels": sorted(labels)}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(spec.encode()).hexdigest()

    def _blocked_by(self, repo: str, number: int) -> list[Blocker]:
        result: list[Blocker] = []
        for page in range(1, 21):
            rows = self._api("GET", f"/repos/{self._clean_repo(repo)}/issues/{number}/dependencies/blocked_by",
                             params={"per_page": 100, "page": page})
            if not isinstance(rows, list):
                raise RuntimeError("GitHub returned invalid issue dependency data")
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("number"), int):
                    raise RuntimeError("GitHub returned invalid issue dependency data")
                link = str(row.get("html_url") or "")
                blocker_repo = repository_from_url(link) or repository_from_url(str(row.get("repository_url") or "")) or repo
                result.append(Blocker(number=row["number"], title=str(row.get("title") or ""),
                                      url=link, state=str(row.get("state") or "unknown"), repo=blocker_repo))
            if len(rows) < 100:
                return result
        raise RuntimeError("Issue dependency list exceeds safe limit")

    def issue_snapshot(self, task, number: int, *, listing: bool = False) -> IssueSnapshot:
        repo, _ = self._repo(task)
        row = self._api("GET", f"/repos/{self._clean_repo(repo)}/issues/{number}")
        if not isinstance(row, dict) or "pull_request" in row or row.get("number") != number:
            raise ValueError("Selected item is not a GitHub issue")
        return self._snapshot_from_row(repo, row)

    def _snapshot_from_row(self, repo: str, row: dict) -> IssueSnapshot:
        number = row["number"]
        labels = [str(item.get("name", "")) for item in row.get("labels", []) if isinstance(item, dict)]
        ready = "ready-for-agent" in labels
        blockers_known = True
        try:
            blockers = self._blocked_by(repo, number)
        except Exception:
            blockers = []
            blockers_known = False
        open_blockers = [blocker for blocker in blockers if blocker.state.casefold() != "closed"]
        status = "ready" if row.get("state") == "open" and ready and not open_blockers and blockers_known else "blocked"
        reason = None
        if not blockers_known:
            reason = "Could not verify this issue's blocking dependencies. Fetch again before running."
        elif row.get("state") != "open":
            reason = "This issue is closed."
        elif not ready:
            reason = "This issue no longer has the ready-for-agent label."
        elif open_blockers:
            reason = "Complete the blocking issues before running this issue."
        return IssueSnapshot(repo=repo, number=number, title=str(row.get("title") or ""),
            body=str(row.get("body") or ""), url=str(row.get("html_url") or ""),
            updated_at=str(row.get("updated_at") or ""), fingerprint=self._issue_fingerprint(row, labels),
            labels=labels, blocked_by=blockers, blocked_reason=reason, status=status)

    def list_ready_issues(self, task, cursor: str | None = None) -> dict[str, Any]:
        """Page only open ready-for-agent issues; cursor is an opaque REST page token."""
        repo, _ = self._repo(task)
        try:
            page = int(base64.urlsafe_b64decode(cursor.encode() + b"==").decode()) if cursor else 1
        except Exception:
            raise ValueError("Invalid issue cursor") from None
        if page < 1 or page > 10000:
            raise ValueError("Invalid issue cursor")
        rows = self._api("GET", f"/repos/{self._clean_repo(repo)}/issues", params={
            "state": "open", "labels": "ready-for-agent", "per_page": 50, "page": page,
            "sort": "updated", "direction": "desc"})
        if not isinstance(rows, list):
            raise RuntimeError("GitHub returned invalid issue data")
        issues = []
        for row in rows:
            if not isinstance(row, dict) or "pull_request" in row:
                continue
            if row.get("state") != "open" or not any(
                isinstance(label, dict) and label.get("name") == "ready-for-agent" for label in row.get("labels", [])
            ):
                continue
            snapshot = self._snapshot_from_row(repo, row)
            issues.append(snapshot)
        if any(issue.status == "ready" for issue in issues):
            try:
                open_prs = self._list_prs(repo)
                for issue in issues:
                    if issue.status != "ready":
                        continue
                    guarded = self.open_pr_guard(task, issue=issue, open_prs=open_prs)
                    if guarded:
                        issue.status = "needs_verification" if guarded == "needs_verification" else "pr_open"
                        issue.pr_url = None if guarded == "needs_verification" else guarded
            except RuntimeError:
                for issue in issues:
                    if issue.status == "ready":
                        issue.status = "blocked"
                        issue.blocked_reason = "Could not verify open automation pull requests. Fetch again before running."
        next_cursor = base64.urlsafe_b64encode(str(page + 1).encode()).decode().rstrip("=") if len(rows) == 50 else None
        return {"repo": repo, "issues": issues, "next_cursor": next_cursor}

    def issue_dependency_graph(self, task) -> IssueDependencyGraph:
        """Fetch every open issue and its direct blockers, then build one complete graph."""
        repo, _ = self._repo(task)
        rows: list[dict[str, Any]] = []
        for page in range(1, 21):
            batch = self._api("GET", f"/repos/{self._clean_repo(repo)}/issues", params={
                "state": "open", "per_page": 100, "page": page})
            if not isinstance(batch, list):
                raise RuntimeError("GitHub returned invalid issue data")
            rows.extend(row for row in batch if isinstance(row, dict) and "pull_request" not in row)
            if len(batch) < 100:
                break
        else:
            raise RuntimeError("Open issue list exceeds safe limit")
        blockers = {row["number"]: self._blocked_by(repo, row["number"])
                    for row in rows if isinstance(row.get("number"), int)}
        return build_issue_graph(repo, rows, blockers, now_iso())

    @staticmethod
    def _marker(task_id: str, run_id: str | None = None, issue=None) -> str:
        issue_marker = f"issue={issue.repo}#{issue.number};" if issue is not None else ""
        return f"{_MARKER_PREFIX}task={task_id};{issue_marker}run={run_id or '*'} -->"

    def _list_prs(self, repo: str, state: str = "open", *, head: str | None = None) -> list[dict]:
        result = []
        for page in range(1, 21):
            params: dict[str, Any] = {"state": state, "per_page": 100, "page": page,
                                     "sort": "created", "direction": "desc"}
            if head:
                params["head"] = head
            rows = self._api("GET", f"/repos/{self._clean_repo(repo)}/pulls", params=params)
            if not isinstance(rows, list):
                raise RuntimeError("GitHub returned an invalid pull request list")
            result.extend(rows)
            if len(rows) < 100:
                return result
        raise RuntimeError("GitHub pull request history exceeds the safe reconciliation limit")

    def open_pr_guard(self, task, issue=None, *, open_prs=None) -> str | None:
        """Reconcile GitHub state and enforce the task or selected issue PR guard."""
        repo, _ = self._repo(task)
        fingerprint = f"issue:{issue.number}" if issue is not None else f"task:{task.id}"
        rows = self._list_prs(repo) if open_prs is None else open_prs
        if issue is not None:
            # The issue is the deduplication identity, independent of which saved task
            # produced a proposal. Legacy task markers remain readable on recurring runs.
            matches = [p for p in rows if _MARKER_PREFIX in (p.get("body") or "")
                       and f"issue={issue.repo}#{issue.number};" in (p.get("body") or "")]
        else:
            prefix = f"{_MARKER_PREFIX}task={task.id};run="
            matches = [p for p in rows if prefix in (p.get("body") or "")]
        if len(matches) > 1:
            return "needs_verification"
        if matches:
            pr = matches[0]
            url = self._valid_pr_url(repo, pr)
            self.automation_store.record_proposal(repo, fingerprint, "open", url)
            return url
        known = self.automation_store.get_proposal(repo, fingerprint)
        if known and known.get("state") != "open":
            known = None
        if known:
            known["fingerprint"] = fingerprint
        if known and (known.get("fingerprint", "").startswith("task:") or known.get("fingerprint", "").startswith("issue:")):
            # GitHub says no open PR: verify the remembered PR URL directly before releasing the guard.
            match = re.fullmatch(rf"https://github\.com/{re.escape(repo)}/pull/(\d+)", known.get("pr_url") or "")
            if not match:
                return "needs_verification"
            try:
                pr = self._api("GET", f"/repos/{self._clean_repo(repo)}/pulls/{match.group(1)}")
            except Exception:
                return "needs_verification"
            if not isinstance(pr, dict) or pr.get("state") == "open":
                return "needs_verification"
            merged = bool(pr.get("merged_at"))
            self.automation_store.record_proposal(repo, known["fingerprint"], "merged" if merged else "closed", known.get("pr_url"))
            self.automation_store.close_proposals_for_pr(repo, known.get("pr_url"), "merged" if merged else "closed")
        return None

    @staticmethod
    def _valid_pr_url(repo: str, pr: dict) -> str:
        number = pr.get("number")
        url = pr.get("html_url")
        if not isinstance(number, int) or number < 1 or url != f"https://github.com/{repo}/pull/{number}":
            raise RuntimeError("GitHub returned an invalid pull request receipt")
        return url

    def _reconcile_run_pr(self, repo: str, task_id: str, run_id: str, issue=None) -> str | None:
        marker = self._marker(task_id, run_id, issue)
        owner = repo.split("/", 1)[0]
        rows = [
            p for p in self._list_prs(repo, state="all", head=f"{owner}:factory/automation-{run_id}")
            if marker in (p.get("body") or "")
        ]
        if len(rows) != 1:
            return None
        return self._valid_pr_url(repo, rows[0])

    def reconcile_publication(self, run) -> str | None:
        """Resolve only this run's exact marker, never another run of the same task."""
        task = self.automation_store.get_run_snapshot(run.id)
        if task is None:
            return None
        repo, _ = self._repo(task)
        return self._reconcile_run_pr(repo, task.id, run.id, run.issue)

    def prepare_publication(self, run, bundle_path, base_commit, summary, verification, *, guard=lambda: None) -> dict[str, Any]:
        """Import agent commit objects into a fresh trusted checkout, then publish safely."""
        task = self.automation_store.get_run_snapshot(run.id)
        if task is None:
            return {"state": "needs_verification", "error": _SAFE_ERROR}
        pushed_phase = False
        try:
            repo, default_branch = self._repo(task)
            token = self._token()
            branch = f"factory/automation-{run.id}"
            prior = self.automation_store.get_receipt(run.id)
            if prior and prior.get("state") == "published":
                return {"state": "published", "pr_url": prior.get("pr_url"), "branch": branch}
            existing = self._reconcile_run_pr(repo, task.id, run.id, run.issue)
            if existing:
                self.automation_store.receipt(run.id, "published", branch=branch, pr_url=existing)
                self.automation_store.record_proposal(repo, f"issue:{run.issue.number}" if run.issue else f"task:{task.id}", "open", existing)
                return {"state": "published", "pr_url": existing, "branch": branch}
            if prior and prior.get("state") in {"pr_intent", "needs_verification"}:
                # A missing match never proves a previous POST was rejected remotely.
                return {"state": "needs_verification", "error": _SAFE_ERROR}
            if run.issue is not None:
                current_issue = self.issue_snapshot(task, run.issue.number)
                if current_issue.status != "ready":
                    return {"state": "needs_decision", "error": "Selected issue is no longer ready for an automation run"}
                if current_issue.fingerprint != run.issue.fingerprint:
                    return {"state": "needs_decision", "error": "Selected issue changed after the run snapshot; review it before publishing"}
            guarded = self.open_pr_guard(task, issue=run.issue)
            if guarded:
                return {"state": "needs_verification"} if guarded == "needs_verification" else {"state": "open_pr", "pr_url": guarded}
            guard()
            with tempfile.TemporaryDirectory(prefix="factory-publish-") as temp:
                root = Path(temp)
                trusted = root / "repo"
                remote = f"https://github.com/{repo}.git"
                self._git_run(["git", "-c", "core.hooksPath=/dev/null", "clone", "--no-checkout", "--", remote, str(trusted)], token=token)
                self._git_run(["git", "-C", str(trusted), "-c", "core.hooksPath=/dev/null", "fetch", "--no-tags", str(Path(bundle_path).resolve()), "HEAD"], token=token)
                candidate = self._git_run(["git", "-C", str(trusted), "rev-parse", "FETCH_HEAD^{commit}"], token=token)
                if not re.fullmatch(r"[0-9a-f]{40,64}", base_commit) or not re.fullmatch(r"[0-9a-f]{40,64}", candidate):
                    raise ValueError("Invalid publication commit")
                patch = self._git_run(["git", "-C", str(trusted), "diff", "--no-ext-diff", "--no-textconv",
                                       "--binary", base_commit, candidate], token=token)
                fingerprint = hashlib.sha256((task.id + ":" + patch).encode()).hexdigest()
                previous = self.automation_store.get_proposal(repo, f"change:{fingerprint}")
                if previous and previous.get("state") in {"closed", "declined"}:
                    self.automation_store.receipt(run.id, "needs_decision", branch=branch, commit_sha=candidate,
                                                  pr_url=previous.get("pr_url"), detail="previously closed change")
                    return {"state": "previously_closed", "pr_url": previous.get("pr_url")}
                self._git_run(["git", "-C", str(trusted), "fetch", "origin", base_commit], token=token)
                self._git_run(["git", "-C", str(trusted), "merge-base", "--is-ancestor", base_commit, candidate], token=token)
                self._git_run(["git", "-C", str(trusted), "-c", "core.hooksPath=/dev/null", "checkout", "-B", branch, candidate], token=token)
                pushed_phase = True
                self.automation_store.receipt(run.id, "push_intent", branch=branch, commit_sha=candidate, detail="push")
                try:
                    guard()
                    self._git_run(["git", "-C", str(trusted), "-c", "core.hooksPath=/dev/null", "push", "origin", f"HEAD:refs/heads/{branch}"], token=token)
                except Exception:
                    # A deterministic branch is safe to inspect; never assume a failed push failed remotely.
                    remote_sha = self._git_run(["git", "-C", str(trusted), "ls-remote", "origin", f"refs/heads/{branch}"], token=token)
                    if remote_sha == "":
                        self.automation_store.receipt(run.id, "failed", branch=branch, commit_sha=candidate, detail="push failed before remote branch creation")
                        return {"state": "failed", "error": "Trusted git push failed before updating remote branch"}
                    if not remote_sha.startswith(candidate + "\t"):
                        self.automation_store.receipt(run.id, "needs_verification", branch=branch, commit_sha=candidate)
                        return {"state": "needs_verification", "error": _SAFE_ERROR}
                issue_line = f"\n\nCloses #{run.issue.number}" if run.issue is not None else ""
                body = (f"{summary}{issue_line}\n\nVerification: {verification}\n\n"
                        f"{self._marker(task.id, run.id, run.issue)}")
                self.automation_store.receipt(run.id, "pr_intent", branch=branch, commit_sha=candidate, detail="create_pr")
                # Reconcile first, including after restart at the PR intent boundary.
                pr_url = self._reconcile_run_pr(repo, task.id, run.id, run.issue)
                if not pr_url:
                    try:
                        guard()
                        created = self._api("POST", f"/repos/{self._clean_repo(repo)}/pulls", json={
                            "title": summary[:200] or f"Automation: {task.name}", "head": branch,
                            "base": task.branch or default_branch, "body": body})
                        pr_url = self._valid_pr_url(repo, created)
                    except Exception:
                        # Any uncertain POST is reconciled exactly once; no blind create retry.
                        pr_url = self._reconcile_run_pr(repo, task.id, run.id, run.issue)
                        if not pr_url:
                            self.automation_store.receipt(run.id, "needs_verification", branch=branch, commit_sha=candidate)
                            return {"state": "needs_verification", "error": _SAFE_ERROR}
                self.automation_store.receipt(run.id, "published", branch=branch, commit_sha=candidate, pr_url=pr_url)
                self.automation_store.record_proposal(repo, f"issue:{run.issue.number}" if run.issue else f"task:{task.id}", "open", pr_url)
                self.automation_store.record_proposal(repo, f"change:{fingerprint}", "open", pr_url)
                return {"state": "published", "pr_url": pr_url, "branch": branch, "commit_sha": candidate}
        except Exception:
            if not pushed_phase:
                return {"state": "failed", "error": "Trusted publication preparation failed before touching GitHub"}
            # Persist ambiguity even when a low-level API or git operation raises a sensitive exception.
            self.automation_store.receipt(run.id, "needs_verification", detail="publication failed or uncertain")
            return {"state": "needs_verification", "error": _SAFE_ERROR}
