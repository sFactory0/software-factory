from __future__ import annotations

from types import SimpleNamespace

import httpx

from sandbox.automations import AutomationStore, Task
from sandbox.automations._github import AutomationGitHub


class FakeFactoryStore:
    def get_repo_catalog(self):
        return SimpleNamespace(org="acme", repos=[SimpleNamespace(full_name="acme/widgets", default_branch="main")])


class GitResult:
    returncode = 0
    stderr = ""

    def __init__(self, stdout=""):
        self.stdout = stdout


def make_task(store):
    task = Task(id="task-1", name="nightly", repo="acme/widgets", branch="main",
                issue_labels=["ready-for-agent"])
    store.create_task(task)
    return task


def test_checkout_uses_catalog_and_clean_git_environment(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    seen = []

    def runner(args, **kwargs):
        seen.append((args, kwargs))
        assert "private-token" not in " ".join(args)
        assert kwargs["env"]["GIT_TOKEN"] == "private-token"
        assert "GIT_CONFIG_GLOBAL" in kwargs["env"]
        return GitResult("a" * 40 if "rev-parse" in args else "")

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "private-token", git_runner=runner)
    assert api.prepare_checkout(task, tmp_path / "checkout", "main") == "a" * 40
    assert len(seen) == 4


def test_eligible_issues_excludes_pull_requests(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)

    def handler(request):
        return httpx.Response(200, json=[
            {"number": 3, "title": "Issue", "html_url": "https://github.com/acme/widgets/issues/3", "labels": [{"name": "ready-for-agent"}]},
            {"number": 4, "title": "PR", "pull_request": {}, "labels": []},
        ])

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler))
    issues = api.eligible_issues(task)
    assert [issue["number"] for issue in issues] == [3]


def test_issue_inbox_filters_ready_label_excludes_pr_and_reports_blockers(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[{"number": 2, "title": "Prerequisite", "html_url": "https://github.com/acme/widgets/issues/2", "state": "open"}])
        if request.url.path.endswith("/issues/3"):
            return httpx.Response(200, json={"number": 3, "state": "open", "title": "Issue", "body": "Complete spec",
                "html_url": "https://github.com/acme/widgets/issues/3", "updated_at": "2026-01-01T00:00:00Z",
                "labels": [{"name": "ready-for-agent"}]})
        return httpx.Response(200, json=[
            {"number": 3, "state": "open", "title": "Issue", "body": "Complete spec",
             "html_url": "https://github.com/acme/widgets/issues/3", "updated_at": "2026-01-01T00:00:00Z",
             "labels": [{"name": "ready-for-agent"}]},
            {"number": 4, "title": "Pull request", "pull_request": {}}])

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler))
    page = api.list_ready_issues(task)
    assert page["repo"] == "acme/widgets" and page["next_cursor"] is None
    assert len(page["issues"]) == 1
    issue = page["issues"][0]
    assert issue.body == "Complete spec" and issue.status == "blocked"
    assert issue.blocked_by[0].number == 2
    listed = next(request for request in calls if request.url.path.endswith("/issues"))
    assert listed.url.params["labels"] == "ready-for-agent"
    assert listed.url.params["state"] == "open"


def test_closed_issue_is_blocked_even_when_ready_label_remains(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)

    def handler(request):
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"number": 3, "state": "closed", "title": "Issue", "body": "Spec",
            "html_url": "https://github.com/acme/widgets/issues/3", "updated_at": "now",
            "labels": [{"name": "ready-for-agent"}]})

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler))
    assert api.issue_snapshot(task, 3).status == "blocked"


def test_uncertain_pr_creation_reconciles_and_returns_needs_verification(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    run = store.create_run(task, "manual")
    calls = []

    def handler(request):
        calls.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(503, json={"message": "uncertain"})

    def runner(args, **kwargs):
        if "rev-parse" in args:
            return GitResult("b" * 40)
        if "ls-remote" in args:
            return GitResult("b" * 40 + "\trefs/heads/factory/automation-" + run.id)
        return GitResult()

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler), git_runner=runner)
    result = api.prepare_publication(run, tmp_path / "change.bundle", "a" * 40, "Change", "pytest passed")
    assert result["state"] == "needs_verification"
    assert [m for m, _ in calls] == ["GET", "GET", "GET", "POST", "GET"]
    assert f"head=acme%3Afactory%2Fautomation-{run.id}" in calls[-1][1]
    assert store.get_receipt(run.id)["state"] == "needs_verification"
    again = api.prepare_publication(run, tmp_path / "change.bundle", "a" * 40, "Change", "pytest passed")
    assert again["state"] == "needs_verification"
    assert [m for m, _ in calls].count("POST") == 1


def test_open_guard_matches_real_run_marker_and_is_scoped_to_task(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    def handler(request):
        return httpx.Response(200, json=[{"number": 7, "html_url": "https://github.com/acme/widgets/pull/7",
                                         "body": AutomationGitHub._marker(task.id, "actual-run-id")}])
    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler))
    assert api.open_pr_guard(task) == "https://github.com/acme/widgets/pull/7"
    unrelated = task.model_copy(update={"id": "other-task"})
    assert api.open_pr_guard(unrelated) is None
