from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from sandbox.automations import AutomationStore, Task
from sandbox.automations._github import AutomationGitHub

from automation_artifact_support import make_artifact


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


def test_issue_snapshot_excludes_pull_requests_and_records_blocker_context(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)

    def handler(request):
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[
                {
                    "number": 2,
                    "title": "Prerequisite",
                    "html_url": "https://github.com/acme/widgets/issues/2",
                    "state": "open",
                }
            ])
        return httpx.Response(200, json=[
            {
                "number": 3,
                "state": "open",
                "title": "Issue",
                "body": "Complete spec",
                "html_url": "https://github.com/acme/widgets/issues/3",
                "updated_at": "2026-01-01T00:00:00Z",
                "labels": [{"name": "ready-for-agent"}],
            },
            {"number": 4, "title": "Pull request", "pull_request": {}},
        ])

    api = AutomationGitHub(
        FakeFactoryStore(),
        store,
        token_resolver=lambda: "token",
        http_transport=httpx.MockTransport(handler),
    )
    graph = api.issue_dependency_graph(task)
    assert [issue.number for issue in graph.issues] == [3]
    assert graph.issues[0].ready is True and graph.issues[0].blocked is True
    assert [node.number for node in graph.nodes] == [3, 2]
    assert graph.nodes[1].context is True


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
        if "diff" in args:
            return GitResult("src/change.py" if "--name-only" in args else "diff --git a/src/change.py b/src/change.py")
        return GitResult()

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler), git_runner=runner)
    artifact = make_artifact(tmp_path, run, base="a" * 40, head="b" * 40)
    result = api.prepare_publication(run, artifact, "a" * 40, "Change", "pytest passed")
    assert result["state"] == "needs_verification"
    assert [m for m, _ in calls] == ["GET", "GET", "GET", "POST", "GET"]
    assert f"head=acme%3Afactory%2Fautomation-{run.id}" in calls[-1][1]
    assert store.get_receipt(run.id)["state"] == "needs_verification"
    again = api.prepare_publication(run, artifact, "a" * 40, "Change", "pytest passed")
    assert again["state"] == "needs_verification"
    assert [m for m, _ in calls].count("POST") == 1


def test_publication_refuses_committed_credential_paths_before_touching_github(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    run = store.create_run(task, "manual")
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json=[])

    def runner(args, **kwargs):
        if "rev-parse" in args:
            return GitResult("b" * 40)
        if "diff" in args and "--name-only" in args:
            return GitResult("src/ok.py\napps/web/.env")
        return GitResult()

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler), git_runner=runner)
    artifact = make_artifact(tmp_path, run, base="a" * 40, head="b" * 40)
    result = api.prepare_publication(run, artifact, "a" * 40, "Change", "[]")
    assert result["state"] == "failed"
    assert "credential paths" in result["error"]
    assert all(method == "GET" for method, _path in calls)
    assert store.get_receipt(run.id) is None


def test_publication_requires_a_validated_host_artifact(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)
    run = store.create_run(task, "manual")
    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[])))
    result = api.prepare_publication(run, tmp_path / "change.bundle", "a" * 40, "Change", "[]")
    assert result["state"] == "failed"
    assert "validated host-side bundle" in result["error"]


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


def test_issue_authorization_replaces_only_the_ready_label_requirement(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    task = make_task(store)

    def handler(request):
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"number": 3, "state": "open", "title": "Issue",
            "body": "Reviewed spec", "html_url": "https://github.com/acme/widgets/issues/3",
            "updated_at": "now", "labels": [{"name": "bug"}]})

    api = AutomationGitHub(FakeFactoryStore(), store, token_resolver=lambda: "token",
                           http_transport=httpx.MockTransport(handler))

    assert api.issue_snapshot(task, 3).status == "blocked"
    assert api.issue_snapshot(task, 3, authorized=True).status == "ready"


def test_automation_api_uses_shared_headers_and_accepts_success_statuses(tmp_path):
    store = AutomationStore(tmp_path / "automation.db")
    make_task(store)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(201, json={"number": 1, "html_url": "https://github.com/acme/widgets/issues/1"})

    api = AutomationGitHub(
        FakeFactoryStore(),
        store,
        token_resolver=lambda: "secret-token",
        http_transport=httpx.MockTransport(handler),
    )
    assert api._api("POST", "/repos/acme/widgets/issues", json={"title": "x"})["number"] == 1
    request = seen[0]
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert request.headers["User-Agent"] == "software-factory-automations"


def test_automation_api_refuses_redirects_and_hides_the_response_body(tmp_path):
    from sandbox.automations._github import GitHubRequestError

    store = AutomationStore(tmp_path / "automation.db")
    make_task(store)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            302,
            headers={"Location": "https://evil.example/steal", "X-Secret": "secret-token"},
            json={"message": "secret-token"},
        )

    api = AutomationGitHub(
        FakeFactoryStore(),
        store,
        token_resolver=lambda: "secret-token",
        http_transport=httpx.MockTransport(handler),
    )
    with pytest.raises(GitHubRequestError) as failure:
        api._api("GET", "/repos/acme/widgets")
    assert failure.value.status_code == 302 and failure.value.definitive is False
    assert len(calls) == 1
    assert "secret-token" not in str(failure.value)
