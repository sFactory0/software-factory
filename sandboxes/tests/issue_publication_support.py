"""Fixtures for issue-page checks, PR publication, and completion comments."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx

from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automations import AutomationStore, Readiness, Task
from sandbox.automations._github import AutomationGitHub
from sandbox.automations._models import IssueSnapshot, ModelSelection

from automation_artifact_support import make_artifact

CATALOG = RepositoryCatalogCache(
    org="acme",
    repos=[
        CachedGitHubRepo(
            full_name="acme/widgets",
            name="widgets",
            owner="acme",
            default_branch="main",
        )
    ],
)
BASE = "a" * 40
CANDIDATE = "b" * 40
PR_URL = "https://github.com/acme/widgets/pull/31"
ISSUE_ROW = {
    "number": 9,
    "state": "open",
    "title": "Publish this Issue",
    "body": "Implement the reviewed change",
    "html_url": "https://github.com/acme/widgets/issues/9",
    "updated_at": "2026-12-07T00:00:00Z",
    "labels": [{"name": "bug"}],
}
ISSUE_FINGERPRINT = AutomationGitHub._issue_fingerprint(ISSUE_ROW, ["bug"])


class GitResult:
    returncode = 0
    stderr = ""

    def __init__(self, stdout=""):
        self.stdout = stdout


def git_runner(args, **_kwargs):
    text = " ".join(args)
    if "rev-parse" in text:
        return GitResult(CANDIDATE)
    if "ls-remote" in text:
        return GitResult(f"{CANDIDATE}\trefs/heads/factory/automation-run")
    if " diff " in f" {text} ":
        return GitResult("diff --git a/file b/file")
    return GitResult()


def fake_factory_store():
    return SimpleNamespace(get_repo_catalog=lambda: CATALOG)


def task(repo="acme/widgets"):
    return Task(
        id="task",
        name="Issue implementation",
        repo=repo,
        branch="main",
        prompt="Implement the Issue",
        required_checks=[["pytest", "-q"]],
        readiness=Readiness(ready=True, detail="ready"),
        image_digest="sha256:" + "c" * 64,
        models=[
            ModelSelection(
                provider="codex",
                sign_in_id="codex-ready",
                model="gpt-implementation",
            )
        ],
    )


def issue_run(
    store,
    *,
    number=9,
    authorized=True,
    source_session_id="s" * 32,
    labels=None,
):
    labels = labels or ["bug"]
    row = {**ISSUE_ROW, "number": number, "labels": [{"name": name} for name in labels]}
    issue = IssueSnapshot(
        repo="acme/widgets",
        number=number,
        title="Publish this Issue",
        body="Implement the reviewed change",
        url=f"https://github.com/acme/widgets/issues/{number}",
        updated_at="2026-12-07T00:00:00Z",
        fingerprint=AutomationGitHub._issue_fingerprint(row, labels),
        labels=labels,
        status="ready",
    )
    run, existing, proposal = store.claim_issue_run(
        task(),
        issue,
        source_session_id=source_session_id if authorized else None,
        issue_authorized=authorized,
        verification_context={"baseline": {"commit": BASE}} if authorized else None,
    )
    assert run is not None and existing is None and proposal is None
    return run, issue


class CheckContainer:
    def __init__(self, *, failed=False, children=None):
        self.failed = failed
        self.children = children or []

    def stage(self, _image, argv, **_kwargs):
        from types import SimpleNamespace

        code = 1 if self.failed and argv == ["fail"] else 0
        return SimpleNamespace(returncode=code, stdout="", stderr="")

    def threads(self):
        return {"threads": self.children}


def executor_for(tmp_path, store, server):
    from types import SimpleNamespace

    from sandbox.automation_runtime import RuntimeExecutor

    value = RuntimeExecutor.__new__(RuntimeExecutor)
    value.store = store
    value.factory_store = SimpleNamespace(root_dir=tmp_path)
    value.github_factory = lambda *_args: server.github(store)
    value.clock = lambda: 0
    value.sleep = lambda _seconds: None
    value._persist = lambda run, _fence, **updates: store.update_run(run.id, **updates)
    value._check = lambda *_args: None
    value._quiesce = lambda *_args: None
    value._bundle = lambda _container, _image, run, _fence, base: make_artifact(
        tmp_path, run, base=base, head=CANDIDATE
    )
    value._remaining = lambda _run: 30
    value._load_meta = lambda *_args: {}
    return value


def artifact_for(tmp_path, run, *, base=BASE, head=CANDIDATE):
    return make_artifact(tmp_path, run, base=base, head=head)


def final(commands):
    return {
        "decision": "implement",
        "summary": "Implemented the reviewed Issue",
        "verification_commands": commands,
    }


def projection(commands):
    return {
        "turnItems": [
            {
                "type": "assistant_message",
                "runId": "t3-1",
                "text": json.dumps(final(commands)),
            }
        ]
    }


def declared_task(checks):
    return task().model_copy(update={"required_checks": checks})


class CommentServer:
    """Stateful scripted GitHub Pulls and Issue-comments endpoints."""

    def __init__(
        self,
        *,
        pr_post_status=201,
        comment_post_status=201,
        pr_creates_on_error=False,
        comment_creates_on_error=False,
        issue_labels=None,
    ):
        self.pulls: list[dict] = []
        self.comments: list[dict] = []
        self.calls: list[tuple[str, str]] = []
        self.pr_post_status = pr_post_status
        self.comment_post_status = comment_post_status
        self.pr_creates_on_error = pr_creates_on_error
        self.comment_creates_on_error = comment_creates_on_error
        self.issue = {
            **ISSUE_ROW,
            "labels": [{"name": name} for name in (issue_labels or ["bug"])],
        }

    def handler(self, request: httpx.Request):
        self.calls.append((request.method, request.url.path))
        path = request.url.path
        if path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[])
        if path == "/repos/acme/widgets/issues/9":
            return httpx.Response(200, json=self.issue)
        if path == "/repos/acme/widgets/pulls" and request.method == "GET":
            head = request.url.params.get("head")
            rows = [row for row in self.pulls if not head or row["head"] == head]
            return httpx.Response(200, json=rows)
        if path == "/repos/acme/widgets/pulls" and request.method == "POST":
            body = __import__("json").loads(request.content)
            number = 30 + len(self.pulls) + 1
            row = {
                "number": number,
                "state": "open",
                "html_url": f"https://github.com/acme/widgets/pull/{number}",
                "body": body["body"],
                "head": f"acme:{body['head']}",
            }
            self.pulls.append(row)
            if self.pr_post_status >= 300:
                return httpx.Response(
                    self.pr_post_status, json={"message": "uncertain"}
                )
            return httpx.Response(201, json=row)
        if path == "/repos/acme/widgets/issues/9/comments" and request.method == "GET":
            return httpx.Response(200, json=self.comments)
        if path == "/repos/acme/widgets/issues/9/comments" and request.method == "POST":
            body = __import__("json").loads(request.content)
            comment_id = 500 + len(self.comments) + 1
            row = {
                "id": comment_id,
                "body": body["body"],
                "html_url": (
                    f"https://github.com/acme/widgets/issues/9#issuecomment-{comment_id}"
                ),
            }
            self.comments.append(row)
            if self.comment_post_status >= 300:
                if not self.comment_creates_on_error:
                    self.comments.pop()
                return httpx.Response(
                    self.comment_post_status, json={"message": "uncertain"}
                )
            return httpx.Response(201, json=row)
        return httpx.Response(404, json={"message": "not found"})

    def github(self, store, *, git=git_runner):
        return AutomationGitHub(
            fake_factory_store(),
            store,
            token_resolver=lambda: "synthetic-token",
            http_transport=httpx.MockTransport(self.handler),
            git_runner=git,
        )


def setup(tmp_path, *, authorized=True, server=None):
    store = AutomationStore(tmp_path / "factory.db")
    store.create_task(task())
    labels = ["bug"] if authorized else ["ready-for-agent", "bug"]
    server = server or CommentServer(issue_labels=labels)
    run, issue = issue_run(store, authorized=authorized, labels=labels)
    return store, run, issue, server, server.github(store)
