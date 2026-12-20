"""Explicit Issue Verification Session Restart and honest lost-history behavior."""
from __future__ import annotations

import json
from datetime import timedelta

from issue_rounds_support import (
    NOW,
    QUESTIONS,
    awaiting,
    client_for,
    findings_for,
    handler_for,
    service_for,
    start,
)
from issue_verification_executor_support import Harness, READY, ROUND_ONE
from sandbox.issue_workspace import VerificationBaseline


class BaselineAdapter:
    def __init__(self, restorable=True):
        self.restorable = restorable
        self.checks = []

    def can_restore(self, repo, commit):
        self.checks.append((repo, commit))
        return self.restorable

    def restore(self, repo, destination, commit):
        raise AssertionError("service restart must not rebuild the checkout inline")


def _failed_session_with_history(client, store):
    session, round_one = awaiting(client, store, QUESTIONS[:1])
    store.update_session(
        session["id"],
        state="failed",
        failure_stage="execution",
        error="The verification runtime was lost",
        baseline=VerificationBaseline(
            commit="c" * 40, verified_at="2026-12-07T12:02:00Z"
        ),
        verified_at="2026-12-07T12:03:00Z",
        finished_at="2026-12-07T12:04:00Z",
        stale=True,
        stale_reason="Reviewed Issue changed",
        thread_id="old-thread",
        container_id="old-container",
        workspace_path="/old/workspace",
        project_id="old-project",
    )
    return session, round_one


def test_restart_preserves_identity_baseline_and_round_history_when_rebuildable(tmp_path):
    handler, calls = handler_for()
    adapter = BaselineAdapter(restorable=True)
    service, store = service_for(
        tmp_path, handler, baseline_factory=lambda _root: adapter
    )
    client = client_for(service)
    session, round_one = _failed_session_with_history(client, store)
    before_calls = len(calls)

    response = client.post(f"/api/issue-workspace/sessions/{session['id']}/restart")

    assert response.status_code == 200, response.text
    restarted = response.json()
    assert restarted["id"] == session["id"]
    assert restarted["state"] == "queued"
    assert restarted["baseline"]["commit"] == "c" * 40
    assert restarted["issue_version"] == session["issue_version"]
    assert [item["index"] for item in restarted["rounds"]] == [1]
    assert restarted["rounds"][0]["state"] == "awaiting"
    assert restarted["rounds"][0]["questions"][0]["text"] == QUESTIONS[0][0]
    assert restarted["findings"]["summary"] == "Findings for round 1"
    assert restarted["stale"] is True
    assert restarted["stale_reason"] == "Reviewed Issue changed"
    assert restarted["restart_pending"] is True
    assert restarted["restarted_at"]
    assert restarted["thread_id"] is None
    assert restarted["container_id"] is None
    assert restarted["workspace_path"] is None
    assert restarted["error"] is None
    assert restarted["checkout_survived"] is False
    assert restarted["conversation_survived"] is False
    assert restarted["previous_session_id"] is None
    assert restarted["history_lost"] is False
    assert adapter.checks == [("acme/widgets", "c" * 40)]
    assert len(calls) == before_calls, "Restart must not re-read GitHub to reuse same session"


def test_restart_creates_honest_new_session_naming_lost_history_when_unrebuildable(
    tmp_path,
):
    handler, calls = handler_for()
    adapter = BaselineAdapter(restorable=False)
    service, store = service_for(
        tmp_path, handler, baseline_factory=lambda _root: adapter
    )
    client = client_for(service)
    previous, _round_one = _failed_session_with_history(client, store)
    before_calls = len(calls)

    response = client.post(f"/api/issue-workspace/sessions/{previous['id']}/restart")

    assert response.status_code == 200, response.text
    created = response.json()
    assert created["id"] != previous["id"]
    assert created["state"] == "queued"
    assert created["previous_session_id"] == previous["id"]
    assert created["history_lost"] is True
    assert "lost" in created["error"].lower()
    assert previous["id"] in created["error"]
    assert created["rounds"] == []
    assert created["findings"] is None
    assert created["baseline"] is None
    assert created["checkout_survived"] is False
    assert created["conversation_survived"] is False
    old = store.get(previous["id"])
    assert old.checkout_survived is False
    assert old.conversation_survived is False
    assert old.abandoned_at
    assert len(calls) > before_calls, "A new session records the current Issue version"


def test_restart_rejects_an_active_session_and_requires_no_provider_call(tmp_path):
    handler, calls = handler_for()
    adapter = BaselineAdapter(restorable=True)
    service, store = service_for(
        tmp_path, handler, baseline_factory=lambda _root: adapter
    )
    client = client_for(service)
    session = start(client).json()

    response = client.post(f"/api/issue-workspace/sessions/{session['id']}/restart")

    assert response.status_code == 409
    assert "active" in response.json()["detail"].lower()
    assert adapter.checks == []
    assert store.get(session["id"]).state == "queued"


def test_history_lost_error_survives_worker_claim_and_restart_state(tmp_path):
    handler, _calls = handler_for()
    service, store = service_for(
        tmp_path, handler, baseline_factory=lambda _root: BaselineAdapter(False)
    )
    client = client_for(service)
    previous, _round_one = _failed_session_with_history(client, store)
    created = client.post(
        f"/api/issue-workspace/sessions/{previous['id']}/restart"
    ).json()

    claimed, fence = store.claim_queued("worker", NOW + timedelta(seconds=1))

    assert claimed.id == created["id"]
    assert claimed.history_lost is True
    assert claimed.previous_session_id == previous["id"]
    assert claimed.error == created["error"]
    store.release(claimed.id, fence)


def test_executor_restart_rebuilds_recorded_baseline_and_preserves_rounds(tmp_path):
    harness = Harness(tmp_path)
    harness.run(ROUND_ONE)
    harness.store.submit_answers(
        harness.session.id, 1, [{"question_id": "r1-1", "mode": "yes"}]
    )
    harness.claim_next(at=NOW + timedelta(minutes=2))
    harness.docker.assistant = json.dumps(READY)
    harness.run()
    ready = harness.store.get(harness.session.id)
    assert ready.state == "ready"
    assert ready.baseline and ready.baseline.commit == "b" * 40
    initial_prepare_calls = harness.baseline.calls
    harness.store.update_session(
        harness.session.id,
        state="queued",
        restart_pending=True,
        restarted_at="2026-12-07T12:10:00Z",
        thread_id=None,
        container_id=None,
        workspace_path=None,
        project_id=None,
        continue_pending=False,
        pending_round=None,
        pending_question_id=None,
        error="The verification runtime was lost",
        failure_stage="preparation",
        finished_at=None,
        deadline_at=(NOW + timedelta(minutes=5)).isoformat(),
        remaining_seconds=None,
        checkout_survived=False,
        conversation_survived=False,
    )
    harness.claim_next(at=NOW + timedelta(minutes=3))
    harness.docker.removed = False
    harness.docker.control_calls.clear()
    harness.docker.assistant = json.dumps(READY)

    updates = harness.run()

    session = harness.store.get(harness.session.id)
    assert updates["state"] == "ready"
    assert harness.docker.removed is True
    assert harness.baseline.calls == initial_prepare_calls, (
        "Restart must not re-clone latest main"
    )
    assert harness.baseline.restore_calls == [
        ("acme/widgets", str(harness.docker.workspace), "b" * 40)
    ]
    assert session.baseline.commit == "b" * 40
    assert [round_.index for round_ in session.rounds] == [1]
    assert session.rounds[0].state == "submitted"
    assert session.restart_pending is False
    assert session.thread_id
    assert session.checkout_survived is True
    assert session.conversation_survived is False
