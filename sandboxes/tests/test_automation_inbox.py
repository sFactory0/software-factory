"""Shared repository configuration, the one Issues snapshot, and retired Inbox routes."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automations import (
    AutomationService,
    AutomationStore,
    Task,
    TaskCreate,
    create_router,
)
from sandbox.automations._graph import build_issue_graph


MODELS = [
    {
        "provider": "codex",
        "model": "gpt",
        "option_key": "reasoningEffort",
        "options": ["low", "high"],
    },
    {
        "provider": "codex",
        "model": "gpt-orchestrator",
        "option_key": "reasoningEffort",
        "options": ["low", "high"],
    },
    {
        "provider": "claude",
        "model": "claude-subagent",
        "option_key": "effort",
        "options": ["low", "high"],
    },
]
ROLES = {
    "orchestrator": {
        "provider": "codex",
        "sign_in_id": "primary",
        "model": "gpt-orchestrator",
        "options": {"reasoningEffort": "high"},
    },
    "subagent": {
        "provider": "claude",
        "sign_in_id": "worker",
        "model": "claude-subagent",
        "options": {"effort": "low"},
    },
}


class FakeGitHub:
    def __init__(self, *, error=None):
        self.reads = 0
        self.tasks = []
        self.error = error

    def issue_dependency_graph(self, task):
        self.reads += 1
        self.tasks.append(task)
        if self.error is not None:
            raise self.error
        return build_issue_graph(
            task.repo,
            [
                {
                    "number": 17,
                    "title": "Add a feature",
                    "state": "open",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "labels": [{"name": "ready-for-agent"}],
                }
            ],
            {},
            "2026-01-02T00:00:00Z",
        )


def setup(tmp_path, *, github=None, sign_in_ready=lambda *_: True):
    store = AutomationStore(tmp_path / "factory.db")
    catalog = RepositoryCatalogCache(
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
    github = github or FakeGitHub()
    service = AutomationService(
        store,
        repo_catalog=catalog,
        allowed_org="acme",
        sign_in_ready=sign_in_ready,
        model_catalog=lambda: MODELS,
        github=github,
    )
    app = FastAPI()
    app.include_router(
        create_router(lambda: service, management_permission=lambda request: True)
    )
    return store, service, github, TestClient(app)


def settings_payload(**overrides):
    payload = {
        "repo": "widgets",
        "branch": "",
        "models": [
            {
                "provider": "codex",
                "sign_in_id": "primary",
                "model": "gpt",
                "options": {"reasoningEffort": "high"},
            }
        ],
        "required_checks": [["pytest", "-q"]],
        "dockerfile": "RUN true",
        "deadline_minutes": 45,
        **ROLES,
        **overrides,
    }
    return payload


def test_repository_settings_are_separate_from_saved_tasks_and_shared(tmp_path):
    store, service, _github, client = setup(tmp_path)
    empty = client.get(
        "/api/automation-repository-settings", params={"repo": "widgets"}
    )
    assert empty.status_code == 200
    assert empty.json()["settings"] is None and "task" not in empty.json()

    saved = client.put("/api/automation-repository-settings", json=settings_payload())
    assert saved.status_code == 200
    settings = saved.json()["settings"]
    assert settings["repo"] == "acme/widgets"
    assert settings["branch"] == "main"
    assert settings["revision"] == 1
    assert settings["readiness"]["ready"] is False
    assert (
        "name" not in settings
        and "enabled" not in settings
        and "schedule_time" not in settings
    )
    assert store.repository_task("acme/widgets") is not None
    assert store.list_tasks() == []
    assert client.get("/api/automations").json()["tasks"] == []

    created = client.post(
        "/api/automations",
        json={"name": "Saved work", "repo": "widgets", "prompt": "Inspect"},
    )
    assert created.status_code == 200
    task = Task.model_validate(created.json())
    assert task.models[0].model == "gpt"
    assert task.orchestrator is not None and task.subagent is not None
    assert task.dockerfile == "RUN true"
    assert task.required_checks == [["pytest", "-q"]]
    assert task.branch == "main"


def test_repository_settings_require_a_verified_signin_and_known_repo(tmp_path):
    _store, _service, _github, client = setup(tmp_path, sign_in_ready=lambda *_: False)
    blocked = client.put("/api/automation-repository-settings", json=settings_payload())
    assert blocked.status_code == 400
    assert "Sign-in" in blocked.json()["detail"]

    outside = client.put(
        "/api/automation-repository-settings",
        json=settings_payload(repo="other/repo"),
    )
    assert outside.status_code == 400


def test_repository_check_queues_the_hidden_revision_and_returns_settings(tmp_path):
    from sandbox.automation_runtime._checks import RuntimeCheckQueue

    store, service, _github, client = setup(tmp_path)
    service.checker = RuntimeCheckQueue(store.database, automations=store).enqueue
    assert (
        client.put(
            "/api/automation-repository-settings", json=settings_payload()
        ).status_code
        == 200
    )
    queued = client.post(
        "/api/automation-repository-settings/check", json={"repo": "widgets"}
    )
    assert queued.status_code == 200
    settings = queued.json()["settings"]
    assert settings["readiness"]["detail"] == "Runtime check queued on Factory Host"
    assert settings["image_digest"] is None
    task = store.repository_task("acme/widgets")
    assert task is not None and task.revision == settings["revision"]


def test_one_snapshot_serves_list_and_dependencies_and_refresh_is_manual(tmp_path):
    store, service, github, client = setup(tmp_path)
    first = client.get("/api/automation-issue-snapshot", params={"repo": "widgets"})
    assert first.status_code == 200
    assert first.json()["snapshot"] is None
    assert github.reads == 0

    refreshed = client.post(
        "/api/automation-issue-snapshot/refresh", json={"repo": "widgets"}
    )
    assert refreshed.status_code == 200
    snapshot = refreshed.json()["snapshot"]
    assert snapshot["refreshed_at"] == "2026-01-02T00:00:00Z"
    assert [issue["number"] for issue in snapshot["issues"]] == [17]
    assert snapshot["issues"][0]["ready"] is True
    assert snapshot["issues"][0]["title"] == "Add a feature"
    assert [node["number"] for node in snapshot["nodes"]] == [17]

    offline = client.get("/api/automation-issue-snapshot", params={"repo": "widgets"})
    assert offline.json()["snapshot"] == snapshot
    assert github.reads == 1
    assert (
        client.post(
            "/api/automation-issue-snapshot/refresh", json={"repo": "outside/repo"}
        ).status_code
        == 400
    )


def test_failed_refresh_keeps_the_previous_complete_snapshot(tmp_path):
    github = FakeGitHub()
    store, service, github, client = setup(tmp_path, github=github)
    assert (
        client.post(
            "/api/automation-issue-snapshot/refresh", json={"repo": "widgets"}
        ).status_code
        == 200
    )
    before = client.get(
        "/api/automation-issue-snapshot", params={"repo": "widgets"}
    ).json()["snapshot"]
    github.error = RuntimeError("GitHub request failed")

    failed = client.post(
        "/api/automation-issue-snapshot/refresh", json={"repo": "widgets"}
    )
    assert failed.status_code == 502
    after = client.get(
        "/api/automation-issue-snapshot", params={"repo": "widgets"}
    ).json()["snapshot"]
    assert after == before
    assert after["refreshed_at"] == "2026-01-02T00:00:00Z"


def test_legacy_task_backed_settings_and_label_workflows_migrate_once(tmp_path):
    store, _service, _github, _client = setup(tmp_path)
    legacy = Task(
        id="legacy",
        name="Legacy repo settings",
        repo="acme/widgets",
        prompt="old prompt",
        schedule_time="09:00",
        enabled=True,
        issue_labels=["automation-filter"],
        models=[
            {
                "provider": "codex",
                "sign_in_id": "primary",
                "model": "gpt",
                "options": {},
            }
        ],
        required_checks=[["pytest"]],
    )
    store.save_repository_task(legacy)
    current = store.get_task("legacy")
    assert current is not None
    store.set_task(
        current.model_copy(
            update={"enabled": True, "issue_labels": ["automation-filter"]}
        )
    )
    saved_task = store.create_task(
        Task(
            id="saved",
            name="Saved label task",
            repo="acme/widgets",
            prompt="work",
            enabled=True,
            issue_labels=["automation-filter"],
        )
    )
    assert saved_task.enabled

    # A new database instance registers the schema again and runs the idempotent hook.
    migrated = AutomationStore(tmp_path / "factory.db")
    hidden = migrated.get_task("legacy")
    assert hidden is not None
    assert hidden.enabled is False and hidden.issue_labels == []
    assert hidden.skill == "" and hidden.files == {}
    assert hidden.prompt == "old prompt"
    assert [task.id for task in migrated.list_tasks()] == ["saved"]  # the mapped revision is hidden
    saved = migrated.get_task("saved")
    assert saved is not None
    assert saved.enabled is False and saved.issue_labels == []
    assert saved.prompt == "work"
    assert migrated.repository_settings("acme/widgets").models[0].model == "gpt"
    assert [task.id for task in migrated.list_tasks()] == ["saved"]

    # Re-registering the migrated database is a no-op.
    again = AutomationStore(tmp_path / "factory.db")
    assert again.get_task("legacy").issue_labels == []
    assert again.get_task("saved").enabled is False


def test_new_label_task_payloads_are_refused(tmp_path):
    _store, _service, _github, client = setup(tmp_path)
    response = client.post(
        "/api/automations",
        json={
            "name": "Label batch",
            "repo": "widgets",
            "prompt": "work",
            "issue_labels": ["automation-filter"],
        },
    )
    assert response.status_code == 400
    assert "Issues page" in response.json()["detail"]
