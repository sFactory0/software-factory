from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import httpx
import pytest
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automations import AutomationService, AutomationStore, IssueSnapshot, TaskCreate, create_router
from sandbox.automations._github import AutomationGitHub


class FakeGitHub:
    def __init__(self):
        self.reads = 0
        self.issue = IssueSnapshot(repo="acme/widgets", number=17, title="Add a feature",
            body="Full issue body", url="https://github.com/acme/widgets/issues/17",
            updated_at="2026-01-01T00:00:00Z", fingerprint="spec-a", labels=["ready-for-agent"])

    def list_ready_issues(self, task, cursor=None):
        self.reads += 1
        return {"repo": task.repo, "issues": [self.issue.model_copy(deep=True)], "next_cursor": "next"}

    def issue_snapshot(self, task, number):
        self.reads += 1
        return self.issue.model_copy(deep=True)

    def open_pr_guard(self, task, issue=None):
        return None


def setup(tmp_path):
    store = AutomationStore(tmp_path / "factory.db")
    catalog = RepositoryCatalogCache(org="acme", repos=[CachedGitHubRepo(
        full_name="acme/widgets", name="widgets", owner="acme", default_branch="main")])
    github = FakeGitHub()
    service = AutomationService(store, repo_catalog=catalog, allowed_org="acme",
        sign_in_ready=lambda *_: True, github=github)
    app = FastAPI()
    app.include_router(create_router(lambda: service, management_permission=lambda request: True))
    return store, service, github, TestClient(app)


def save_ready(service):
    result = service.save_repository_settings(TaskCreate(name="Inbox", repo="widgets", prompt="Implement selected issue",
        models=[{"provider": "codex", "sign_in_id": "primary", "model": "gpt", "options": {}}]))
    task = result["task"]
    task = service.store.set_task(type(task).model_validate({**task.model_dump(), "readiness": {"ready": True, "detail": "checked", "checks": []}, "image_digest": "sha256:pinned"}))
    return task


def test_repo_settings_are_explicit_and_issue_reads_are_demanded(tmp_path):
    store, service, github, client = setup(tmp_path)
    saved = client.put("/api/automation-repository-settings", json={"name": "Inbox", "repo": "widgets", "prompt": "Implement"})
    assert saved.status_code == 200
    assert saved.json()["repo"] == "acme/widgets"
    assert client.get("/api/automation-repository-settings", params={"repo": "widgets"}).json()["task"]["id"] == saved.json()["task"]["id"]
    assert github.reads == 0
    issues = client.get("/api/automation-issues", params={"repo": "widgets"})
    assert issues.status_code == 200
    assert issues.json()["issues"][0]["body"] == "Full issue body"
    assert issues.json()["next_cursor"] == "next"
    assert github.reads == 1
    assert client.get("/api/automations").status_code == 200
    assert github.reads == 1


def test_old_waiting_questions_remain_visible_beyond_recent_history_limit(tmp_path):
    store, service, github, client = setup(tmp_path)
    task = save_ready(service)
    waiting, _, _ = store.claim_issue_run(task, github.issue)
    store.update_run(waiting.id, status="awaiting_input", pending_inputs=[{
        "id": "old-request", "question_id": "scope", "question": "Which scope?", "state": "pending"}])
    for _ in range(101):
        finished = store.create_run(task, "manual")
        store.update_run(finished.id, status="no_change")

    response = client.get("/api/automations")

    assert response.status_code == 200
    rows = response.json()["runs"]
    assert len({row["id"] for row in rows}) == len(rows)
    restored = next(row for row in rows if row["id"] == waiting.id)
    assert restored["status"] == "awaiting_input"
    assert restored["pending_inputs"][0]["question"] == "Which scope?"
    assert github.reads == 0


def test_changed_and_unready_issue_spec_never_queues(tmp_path):
    store, service, github, client = setup(tmp_path)
    save_ready(service)
    changed = client.post("/api/automation-issues/run", json={"repo": "widgets", "number": 17, "fingerprint": "old"})
    assert changed.json()["status"] == "review_required"
    assert changed.json()["issue"]["body"] == "Full issue body"
    github.issue = github.issue.model_copy(update={"labels": [], "fingerprint": "spec-b", "status": "blocked"})
    blocked = client.post("/api/automation-issues/run", json={"repo": "widgets", "number": 17, "fingerprint": "spec-b"})
    assert blocked.json()["status"] == "blocked"
    assert store.list_runs() == []


def test_issue_claim_is_atomic_and_distinct_issues_can_share_task(tmp_path):
    store, service, github, _ = setup(tmp_path)
    task = save_ready(service)
    issue = github.issue
    barrier = Barrier(2)

    def claim():
        barrier.wait()
        return store.claim_issue_run(task, issue)[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: claim(), range(2)))
    assert sum(run is not None for run in claims) == 1
    other = issue.model_copy(update={"number": 18, "url": "https://github.com/acme/widgets/issues/18"})
    run, duplicate, proposal = store.claim_issue_run(task, other)
    assert run and duplicate is None and proposal is None
    assert store.get_run(run.id).issue.body == "Full issue body"


def test_issue_resume_rechecks_spec_and_preserves_the_original_snapshot(tmp_path):
    store, service, github, _ = setup(tmp_path)
    task = save_ready(service)
    original, _, _ = store.claim_issue_run(task, github.issue)
    store.update_run(original.id, status="failed", base_commit="a" * 40)
    github.issue = github.issue.model_copy(update={"fingerprint": "spec-b", "body": "Changed spec"})
    with pytest.raises(ValueError, match="specification changed"):
        service.resume(original.id)
    assert len(store.list_runs()) == 1
    assert store.get_run(original.id).issue.body == "Full issue body"


def test_repository_authorization_and_missing_settings_fail_without_run(tmp_path):
    store, service, github, client = setup(tmp_path)
    assert client.get("/api/automation-issues", params={"repo": "acme/other"}).status_code == 400
    result = client.post("/api/automation-issues/run", json={"repo": "widgets", "number": 17, "fingerprint": "spec-a"})
    assert result.status_code == 400
    assert "Save automation settings" in result.json()["detail"]
    assert store.list_runs() == []


def test_github_issue_snapshot_preserves_long_body_and_fails_closed_on_unknown_blockers(tmp_path):
    store = AutomationStore(tmp_path / "github.db")
    task = save_ready(AutomationService(store, repo_catalog=RepositoryCatalogCache(org="acme", repos=[CachedGitHubRepo(
        full_name="acme/widgets", name="widgets", owner="acme", default_branch="main")]),
        sign_in_ready=lambda *_: True, github=FakeGitHub()))
    body = "spec " * 6000

    def handler(request):
        if request.url.path.endswith("/dependencies/blocked_by"):
            return httpx.Response(403, json={"message": "forbidden"})
        return httpx.Response(200, json={"number": 17, "state": "open", "title": "Long spec", "body": body,
            "html_url": "https://github.com/acme/widgets/issues/17", "updated_at": "now",
            "labels": [{"name": "ready-for-agent"}]})

    api = AutomationGitHub(SimpleNamespace(get_repo_catalog=lambda: RepositoryCatalogCache(org="acme", repos=[CachedGitHubRepo(
        full_name="acme/widgets", name="widgets", owner="acme", default_branch="main")])), store,
        token_resolver=lambda: "token", http_transport=httpx.MockTransport(handler))
    issue = api.issue_snapshot(task, 17)
    assert issue.body == body
    assert issue.status == "blocked" and issue.blocked_by == []


def test_open_issue_pr_guard_is_independent_of_task_identity(tmp_path):
    store, service, github, _ = setup(tmp_path)
    task = save_ready(service)
    issue = github.issue
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=[{"number": 44, "html_url": "https://github.com/acme/widgets/pull/44",
            "body": f"<!-- software-factory-automation:task=older-task;issue=acme/widgets#17;run=old -->"}])

    api = AutomationGitHub(SimpleNamespace(get_repo_catalog=lambda: service.repo_catalog), store,
        token_resolver=lambda: "token", http_transport=httpx.MockTransport(handler))
    result = api.open_pr_guard(task, issue=issue)
    assert result == "https://github.com/acme/widgets/pull/44"
    assert store.get_proposal("acme/widgets", "issue:17")["state"] == "open"


def test_fetch_does_not_require_execution_settings(tmp_path):
    store, _service, github, client = setup(tmp_path)
    response = client.get("/api/automation-issues", params={"repo": "widgets"})
    assert response.status_code == 200
    assert response.json()["issues"][0]["number"] == 17
    assert github.reads == 1
    assert store.repository_task("acme/widgets") is None
    assert store.list_runs() == []


def test_proposal_recorded_during_run_check_returns_existing_pr(tmp_path):
    store, service, github, client = setup(tmp_path)
    save_ready(service)
    url = "https://github.com/acme/widgets/pull/44"

    def publication_finishes(task, issue=None):
        store.record_proposal(task.repo, "issue:17", "open", url)
        return None

    github.open_pr_guard = publication_finishes
    response = client.post("/api/automation-issues/run", json={
        "repo": "widgets", "number": 17, "fingerprint": "spec-a"})
    assert response.status_code == 200
    assert response.json()["status"] == "existing"
    assert response.json()["issue"]["pr_url"] == url
    assert store.list_runs() == []


def test_issue_claim_observes_proposal_with_canonical_repository_case(tmp_path):
    store, service, github, _client = setup(tmp_path)
    task = save_ready(service)
    store.record_proposal("Acme/Widgets", "issue:17", "open", "https://github.com/acme/widgets/pull/44")
    run, existing, proposal = store.claim_issue_run(task, github.issue)
    assert run is None and existing is None
    assert proposal["state"] == "open"
    assert store.list_runs() == []


def test_fetch_reuses_list_payload_and_one_pr_list_for_the_page(tmp_path):
    store, service, _github, _client = setup(tmp_path)
    save_ready(service)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/issues"):
            return httpx.Response(200, json=[{
                "number": number, "state": "open", "title": f"Issue {number}", "body": "Full specification",
                "html_url": f"https://github.com/acme/widgets/issues/{number}", "updated_at": "now",
                "labels": [{"name": "ready-for-agent"}],
            } for number in (17, 18)])
        if request.url.path.endswith("/dependencies/blocked_by") or request.url.path.endswith("/pulls"):
            return httpx.Response(200, json=[])
        raise AssertionError(f"Unnecessary GitHub request: {request.url.path}")

    service.github = AutomationGitHub(SimpleNamespace(get_repo_catalog=lambda: service.repo_catalog), store,
        token_resolver=lambda: "token", http_transport=httpx.MockTransport(handler))
    page = service.list_automation_issues("widgets")
    assert [issue.number for issue in page["issues"]] == [17, 18]
    assert calls == ["/repos/acme/widgets/issues", "/repos/acme/widgets/issues/17/dependencies/blocked_by",
                     "/repos/acme/widgets/issues/18/dependencies/blocked_by", "/repos/acme/widgets/pulls"]
