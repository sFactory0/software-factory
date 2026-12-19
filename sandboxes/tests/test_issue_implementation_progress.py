"""Implementation progress, durable resume, and run-question answers on the issue page."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.automations import AutomationService, AutomationStore
from sandbox.issue_workspace import IssueWorkspaceStore, create_router
from sandbox.automations._routes import create_router as create_automations_router
from issue_implementation_support import (
    CATALOG,
    MODELS,
    ORCHESTRATOR,
    SUBAGENT,
    github_for,
    handler_for,
    ready_session,
    remote_with_main,
    service_for,
    settings_task,
)

pytestmark = pytest.mark.slow_sandbox


def setup(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    handler, calls = handler_for()
    store = IssueWorkspaceStore(
        tmp_path / "factory.db", automations=AutomationStore(tmp_path / "factory.db")
    )
    store.automations.save_repository_task(settings_task())
    service = service_for(tmp_path, handler, remote=remote, store=store)
    detail = service.issue("widgets", 9)
    session = ready_session(store, detail, first)
    return remote, work, first, handler, calls, store, service, session


def automation_service(store, service):
    return AutomationService(
        store.automations,
        repo_catalog=CATALOG,
        allowed_org="acme",
        sign_in_ready=lambda provider, sign_in: (
            sign_in in {"codex-ready", "claude-ready"}
        ),
        model_catalog=lambda: MODELS,
        github=service.github,
    )


def app_for(service, store):
    app = FastAPI()
    app.include_router(
        create_router(lambda: service, management_permission=lambda _r: True)
    )
    automation = automation_service(store, service)
    app.include_router(
        create_automations_router(
            lambda: automation, management_permission=lambda _r: True
        )
    )
    return TestClient(app)


def dispatch(client, session_id="s" * 32, brief=None):
    body = {"orchestrator": ORCHESTRATOR, "subagent": SUBAGENT}
    if brief is not None:
        body["brief"] = brief
    response = client.post(
        f"/api/issue-workspace/sessions/{session_id}/implement",
        json=body,
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    "run_status,expected",
    [
        ("queued", "implementing"),
        ("preparing", "implementing"),
        ("running", "implementing"),
        ("awaiting_input", "implementing"),
        ("checking", "checking"),
        ("publishing", "publishing"),
        ("completed", "completed"),
        ("no_change", "completed"),
        ("needs_decision", "needs_decision"),
        ("quota_blocked", "quota_blocked"),
        ("failed", "failed"),
        ("timed_out", "failed"),
        ("interrupted", "failed"),
        ("needs_verification", "failed"),
        ("partial", "partial"),
        ("cancelled", "cancelled"),
    ],
)
def test_progress_maps_each_run_status_into_the_durable_session_state(
    tmp_path, run_status, expected
):
    _remote, _work, _first, _handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    run_id = body["run"]["id"]
    store.automations.update_run(
        run_id,
        status=run_status,
        error="failed in the runtime" if run_status == "failed" else None,
        finished_at="2026-12-07T04:00:00Z",
    )

    response = client.get(f"/api/issue-workspace/sessions/{session.id}/progress")

    assert response.status_code == 200
    progress = response.json()
    assert progress["session"]["state"] == expected
    assert progress["run"]["id"] == run_id
    assert progress["run"]["status"] == run_status
    assert store.get(session.id).state == expected


def test_progress_returns_the_linked_run_projection_and_publication_placeholder(
    tmp_path,
):
    _remote, _work, _first, _handler, calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client, brief="Use the reviewed plan.")
    run_id = body["run"]["id"]
    store.automations.update_run(
        run_id,
        status="awaiting_input",
        started_at="2026-12-07T03:10:00Z",
        summary="Running the integration plan",
        error=None,
        pr_url=None,
        pending_inputs=[
            {
                "id": "req-1",
                "question_id": "scope",
                "question": "Keep the legacy endpoint?",
                "state": "pending",
            }
        ],
        logs=["Run preparing", "Run running"],
        orchestration={
            "orchestrator": {"status": "running", "model": "gpt-verification"},
            "plan": {"subtasks": [{"id": "task-1", "title": "Update the route"}]},
            "subtasks": [
                {
                    "id": "child-1",
                    "title": "Update the route",
                    "status": "running",
                }
            ],
            "events": [],
        },
    )
    before = len(calls)

    response = client.get(f"/api/issue-workspace/sessions/{session.id}/progress")

    assert response.status_code == 200
    progress = response.json()
    run = progress["run"]
    assert run["status"] == "awaiting_input"
    assert run["started_at"] == "2026-12-07T03:10:00Z"
    assert run["summary"] == "Running the integration plan"
    assert run["error"] is None
    assert run["pr_url"] is None
    assert run["pending_inputs"][0]["question"] == "Keep the legacy endpoint?"
    assert run["logs"] == ["Run preparing", "Run running"]
    assert run["orchestration"]["subtasks"][0]["title"] == "Update the route"
    assert run["issue_authorized"] is True
    assert run["source_session_id"] == session.id
    assert progress["publication"] is None
    assert len(calls) == before


def test_transport_failure_is_distinct_from_a_confirmed_run_failure(
    tmp_path, monkeypatch
):
    _remote, _work, _first, _handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    run_id = body["run"]["id"]

    def unreadable(_run_id):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(store.automations, "get_run", unreadable)
    transport = client.get(f"/api/issue-workspace/sessions/{session.id}/progress")
    assert transport.status_code == 502
    assert "could not be read" in transport.json()["detail"]
    assert store.get(session.id).state == "implementing"

    monkeypatch.undo()
    store.automations.update_run(
        run_id,
        status="failed",
        error="The selected subagent could not finish the plan",
        finished_at="2026-12-07T04:00:00Z",
    )
    failed = client.get(f"/api/issue-workspace/sessions/{session.id}/progress")
    assert failed.status_code == 200
    assert failed.json()["session"]["state"] == "failed"
    assert (
        failed.json()["run"]["error"]
        == "The selected subagent could not finish the plan"
    )


def test_answering_an_implementation_question_resumes_the_same_run_and_session(
    tmp_path,
):
    _remote, _work, _first, _handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    run_id = body["run"]["id"]
    store.automations.update_run(
        run_id,
        status="awaiting_input",
        pending_inputs=[
            {
                "id": "req-1",
                "question_id": "scope",
                "question": "Keep the legacy endpoint?",
                "state": "pending",
            }
        ],
        awaiting_input_since="2026-12-07T03:30:00Z",
        remaining_seconds=900,
    )

    response = client.post(
        f"/api/automation-runs/{run_id}/answer",
        json={"request_id": "req-1", "answers": {"scope": "Keep it and add a test."}},
    )

    assert response.status_code == 200
    answered = response.json()
    assert answered["id"] == run_id
    assert answered["status"] == "queued"
    assert answered["continue_pending"] is True
    assert answered["input_answers"][0]["answers"] == {
        "scope": "Keep it and add a test."
    }
    runs = store.automations.list_runs()
    assert len(runs) == 1 and runs[0].id == run_id
    current = store.get(session.id)
    assert current.run_id == run_id
    assert current.state == "implementing"
    assert [round_.index for round_ in current.rounds] == [1]
    progress = client.get(f"/api/issue-workspace/sessions/{session.id}/progress").json()
    assert progress["run"]["id"] == run_id
    assert progress["run"]["status"] == "queued"
    assert progress["session"]["state"] == "implementing"


def test_progress_exposes_pr_and_comment_receipts_for_success_and_partial(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    run_id = body["run"]["id"]
    store.automations.receipt(
        run_id, "published", pr_url="https://github.com/acme/widgets/pull/12"
    )
    store.automations.comment_receipt(
        run_id,
        "commented",
        comment_id=501,
        comment_url="https://github.com/acme/widgets/issues/9#issuecomment-501",
    )
    store.automations.update_run(
        run_id,
        status="completed",
        pr_url="https://github.com/acme/widgets/pull/12",
        comment_state="commented",
        comment_url="https://github.com/acme/widgets/issues/9#issuecomment-501",
        verification=[{"command": ["pytest"], "exit_code": 0}],
    )

    success = client.get(f"/api/issue-workspace/sessions/{session.id}/progress").json()
    assert success["session"]["state"] == "completed"
    assert success["publication"]["state"] == "published"
    assert success["publication"]["pr_url"].endswith("/pull/12")
    assert success["publication"]["comment_state"] == "commented"
    assert success["publication"]["comment_url"].endswith("#issuecomment-501")
    assert success["run"]["verification"] == [{"command": ["pytest"], "exit_code": 0}]

    store.automations.update_run(
        run_id,
        status="partial",
        comment_state="needs_verification",
        error="The pull request was published, but the completion comment was not confirmed",
        failed_stage="commenting",
    )
    partial = client.get(f"/api/issue-workspace/sessions/{session.id}/progress").json()
    assert partial["session"]["state"] == "partial"
    assert partial["run"]["pr_url"].endswith("/pull/12")
    assert partial["run"]["comment_state"] == "needs_verification"
    assert partial["run"]["failed_stage"] == "commenting"
    assert partial["publication"]["comment_state"] == "commented"


def test_progress_survives_a_reopened_store_and_service(tmp_path):
    remote, _work, first, handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    run_id = body["run"]["id"]
    store.automations.update_run(run_id, status="checking")
    db = tmp_path / "factory.db"

    reopened_store = IssueWorkspaceStore(db, automations=AutomationStore(db))
    reopened_service = service_for(
        tmp_path, handler, remote=remote, store=reopened_store
    )
    response = app_for(reopened_service, reopened_store).get(
        f"/api/issue-workspace/sessions/{session.id}/progress"
    )

    assert response.status_code == 200
    assert response.json()["session"]["run_id"] == run_id
    assert response.json()["session"]["state"] == "checking"
    assert response.json()["run"]["id"] == run_id


def test_restart_recovery_links_an_orphaned_run_without_dispatching_again(tmp_path):
    _remote, _work, _first, _handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    body = dispatch(client)
    # Simulate a crash after the run was claimed but before the session link was saved.
    store.update_session(
        session.id, state="ready", run_id=None, finished_at="2026-12-07T03:00:00Z"
    )

    recovered = client.post(
        f"/api/issue-workspace/sessions/{session.id}/implement",
        json={"orchestrator": ORCHESTRATOR, "subagent": SUBAGENT},
    )

    assert recovered.status_code == 200
    assert recovered.json()["run"]["id"] == body["run"]["id"]
    assert len(store.automations.list_runs()) == 1
    assert store.get(session.id).run_id == body["run"]["id"]


def test_repeated_implement_returns_the_same_run_without_a_second_claim(tmp_path):
    remote, _work, first, handler, _calls, store, service, session = setup(tmp_path)
    client = app_for(service, store)
    first_response = dispatch(client)
    second_response = client.post(
        f"/api/issue-workspace/sessions/{session.id}/implement",
        json={"orchestrator": ORCHESTRATOR, "subagent": SUBAGENT},
    )

    assert second_response.status_code == 200
    assert second_response.json()["run"]["id"] == first_response["run"]["id"]
    assert len(store.automations.list_runs()) == 1
    assert store.get(session.id).run_id == first_response["run"]["id"]
