"""Explicit issue-page implementation dispatch through the authenticated routes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.automations import AutomationService, AutomationStore
from sandbox.automations._models import IssueSnapshot
from sandbox.issue_workspace import IssueWorkspaceStore, create_router
from issue_implementation_support import (
    CATALOG,
    MODELS,
    ORCHESTRATOR,
    SUBAGENT,
    answered_round,
    dependency,
    github_for,
    handler_for,
    issue_row,
    move_main,
    pull_row,
    ready_session,
    remote_with_main,
    service_for,
    settings_task,
)

pytestmark = pytest.mark.slow_sandbox


def client_for(service, *, auth=lambda request: True):
    app = FastAPI()
    app.include_router(create_router(lambda: service, management_permission=auth))
    return TestClient(app)


def implement(
    client, *, session_id="s" * 32, orchestrator=None, subagent=None, brief=None
):
    body = {
        "orchestrator": ORCHESTRATOR if orchestrator is None else orchestrator,
        "subagent": SUBAGENT if subagent is None else subagent,
    }
    if brief is not None:
        body["brief"] = brief
    return client.post(
        f"/api/issue-workspace/sessions/{session_id}/implement", json=body
    )


def setup(tmp_path, *, handler_kwargs=None, required_checks=None):
    remote, work, first = remote_with_main(tmp_path)
    handler, calls = handler_for(**(handler_kwargs or {}))
    store = IssueWorkspaceStore(
        tmp_path / "factory.db", automations=AutomationStore(tmp_path / "factory.db")
    )
    store.automations.save_repository_task(
        settings_task(required_checks=required_checks)
    )
    service = service_for(tmp_path, handler, remote=remote, store=store)
    detail = service.issue("widgets", 9)
    session = ready_session(store, detail, first)
    return remote, work, first, handler, calls, store, service, detail, session


def test_implement_dispatches_without_ready_for_agent_and_persists_the_review(tmp_path):
    _remote, _work, first, _handler, _calls, store, service, _detail, session = setup(
        tmp_path
    )
    client = client_for(service)

    response = implement(
        client, brief="Keep the legacy endpoint and add a regression test."
    )

    assert response.status_code == 200
    body = response.json()
    assert body["session"]["state"] == "implementing"
    assert body["session"]["run_id"] == body["run"]["id"]
    assert body["run"]["status"] == "queued"
    run = store.automations.get_run(body["run"]["id"])
    assert run is not None
    assert run.issue_authorized is True
    assert run.source_session_id == session.id
    assert (
        run.issue is not None
        and run.issue.fingerprint == session.issue_version.fingerprint
    )
    assert run.orchestrator.provider == "codex"
    assert run.subagent.provider == "claude"
    snapshot = store.automations.get_run_snapshot(run.id)
    assert snapshot is not None
    assert snapshot.models == [run.orchestrator]
    assert "Keep the legacy endpoint" in snapshot.prompt
    assert "Should the old endpoint be removed?" in snapshot.prompt
    assert "Keep it and add a test." in snapshot.prompt
    assert "The endpoint still exists" in snapshot.prompt
    assert first in snapshot.prompt
    assert "implementation.json" in snapshot.files
    assert (
        '"operator_brief": "Keep the legacy endpoint and add a regression test."'
        in (snapshot.files["implementation.json"])
    )


def test_implement_without_repository_required_checks_is_blocked_with_a_clear_message(
    tmp_path,
):
    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path, required_checks=[]
    )

    response = implement(client_for(service))

    assert response.status_code == 409
    assert "required checks" in response.json()["detail"]
    assert "Repository settings" in response.json()["detail"]
    assert store.automations.list_runs() == []


def test_implement_requires_both_valid_role_selections_before_any_claim(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    client = client_for(service)

    missing = client.post(
        "/api/issue-workspace/sessions/" + "s" * 32 + "/implement",
        json={"orchestrator": ORCHESTRATOR},
    )
    invalid = implement(client, subagent={**SUBAGENT, "model": "not-in-the-catalog"})
    unavailable = implement(
        client, subagent={**SUBAGENT, "sign_in_id": "missing-sign-in"}
    )
    unsupported = implement(
        client, subagent={**SUBAGENT, "options": {"effort": "ultra"}}
    )

    assert missing.status_code == 422
    assert invalid.status_code == 400 and "not available" in invalid.json()["detail"]
    assert unavailable.status_code == 400 and "Sign-in" in unavailable.json()["detail"]
    assert unsupported.status_code == 400
    assert "reasoning option" in unsupported.json()["detail"]
    assert store.automations.list_runs() == []


def test_implement_rejects_a_changed_issue_without_dispatching(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    # Replace the scripted Issue content after verification while keeping its identity.
    handler, _calls = handler_for(row=issue_row(title="A different specification"))
    service.github = github_for(tmp_path, handler)

    response = implement(client_for(service))

    assert response.status_code == 409
    assert "Issue changed" in response.json()["detail"]
    assert store.automations.list_runs() == []


def test_implement_rejects_moved_main_and_requires_reverification(tmp_path):
    _remote, work, first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    second = move_main(work)

    response = implement(client_for(service))

    assert second != first
    assert response.status_code == 409
    assert "Main changed" in response.json()["detail"]
    assert store.automations.list_runs() == []


def test_implement_fails_closed_for_blocked_unknown_and_unreadable_dependencies(
    tmp_path,
):
    open_blocker = [dependency(3, state="open")]
    unknown = [dependency(3, state="mystery")]
    cases = ((open_blocker, 200), (unknown, 200), ([], 403))
    for index, (blocked_by, dependency_status) in enumerate(cases):
        case = tmp_path / f"case-{index}"
        case.mkdir()
        _remote, _work, _first, _handler, _calls, store, service, _detail, _session = (
            setup(
                case,
                handler_kwargs={
                    "blocked_by": blocked_by,
                    "dependency_status": dependency_status,
                },
            )
        )
        response = implement(client_for(service))
        assert response.status_code == 409, (blocked_by, dependency_status)
        assert "blocking dependencies" in response.json()["detail"]
        assert store.automations.list_runs() == []


def test_implement_requires_repository_runtime_readiness(tmp_path):
    for index, (ready, digest) in enumerate(
        ((False, "sha256:" + "b" * 64), (True, None))
    ):
        case = tmp_path / f"runtime-{index}"
        case.mkdir()
        _remote, _work, _first, _handler, _calls, store, service, _detail, _session = (
            setup(case)
        )
        store.automations.set_task(
            settings_task(ready=ready, digest=digest, detail="runtime check failed")
        )
        response = implement(client_for(service))
        assert response.status_code == 409
        assert "runtime is not ready" in response.json()["detail"]
        assert "runtime check failed" in response.json()["detail"]
        assert store.automations.list_runs() == []


def test_implement_requires_repository_automation_settings(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    handler, _calls = handler_for()
    db = tmp_path / "factory.db"
    store = IssueWorkspaceStore(db, automations=AutomationStore(db))
    service = service_for(tmp_path, handler, remote=remote, store=store)
    detail = service.issue("widgets", 9)
    ready_session(store, detail, first)

    response = implement(client_for(service))

    assert response.status_code == 409
    assert "Save repository settings" in response.json()["detail"]
    assert store.automations.list_runs() == []


def test_implement_refuses_an_active_run_or_open_automation_pr(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, detail, _session = setup(
        tmp_path
    )
    issue = IssueSnapshot(
        repo=detail.repo,
        number=detail.number,
        title=detail.title,
        body=detail.body,
        url=detail.url,
        updated_at=detail.updated_at,
        fingerprint=detail.fingerprint,
        labels=detail.labels,
        status="ready",
    )
    existing = store.automations.claim_issue_run(settings_task(), issue)[0]
    response = implement(client_for(service))
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"].lower()
    store.automations.update_run(
        existing.id, status="failed", finished_at="2026-12-07T04:00:00Z"
    )

    handler, _calls = handler_for(pulls=[pull_row()])
    service.github = github_for(tmp_path, handler)
    response = implement(client_for(service))
    assert response.status_code == 409
    assert "pull request" in response.json()["detail"]
    assert len(store.automations.list_runs()) == 1


def test_two_concurrent_implement_requests_produce_one_claim_and_one_run(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, _detail, session = setup(
        tmp_path
    )

    def request_once():
        return implement(client_for(service), session_id=session.id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _index: request_once(), range(2)))

    assert [response.status_code for response in responses] == [200, 200]
    runs = store.automations.list_runs()
    assert len(runs) == 1
    assert runs[0].source_session_id == session.id
    assert {response.json()["run"]["id"] for response in responses} == {runs[0].id}
    assert store.get(session.id).state == "implementing"


def test_implement_is_rejected_before_clarification_or_for_unknown_sessions(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    awaiting = answered_round()
    awaiting = awaiting.model_copy(
        update={
            "state": "awaiting",
            "submitted_at": None,
            "questions": [
                question.model_copy(update={"state": "pending", "answer": None})
                for question in awaiting.questions
            ],
        }
    )
    store.update_session("s" * 32, state="awaiting_answers", rounds=[awaiting])

    waiting = implement(client_for(service))
    unknown = implement(client_for(service), session_id="missing")

    assert waiting.status_code == 409
    assert "not complete" in waiting.json()["detail"]
    assert unknown.status_code == 404
    assert store.automations.list_runs() == []


def test_the_issue_page_implement_route_creates_a_run(tmp_path):
    from sandbox.automations import create_router as create_automations_router

    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    automation = AutomationService(
        store.automations,
        repo_catalog=CATALOG,
        allowed_org="acme",
        sign_in_ready=lambda provider, sign_in: (
            sign_in in {"codex-ready", "claude-ready"}
        ),
        model_catalog=lambda: MODELS,
        github=service.github,
    )
    app = FastAPI()
    app.include_router(
        create_automations_router(
            lambda: automation, management_permission=lambda request: True
        )
    )
    client = TestClient(app)
    assert implement(client_for(service)).status_code == 200
    assert len(store.automations.list_runs()) == 1


def test_implement_route_requires_dashboard_authentication(monkeypatch, tmp_path):
    from sandbox._auth import check_authentication

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "synthetic-password")
    _remote, _work, _first, _handler, _calls, store, service, _detail, _session = setup(
        tmp_path
    )
    client = client_for(service, auth=check_authentication)

    unauthorized = implement(client)
    authorized = client.post(
        "/api/issue-workspace/sessions/" + "s" * 32 + "/implement",
        json={"orchestrator": ORCHESTRATOR, "subagent": SUBAGENT},
        auth=("operator", "synthetic-password"),
    )

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200
