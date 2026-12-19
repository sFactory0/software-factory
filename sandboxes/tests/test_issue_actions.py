"""Reviewed Close/Update actions through the authenticated Issue workspace routes."""

from __future__ import annotations

import pytest
from sandbox.apps._github_repos import RepositoryCatalogCache
from sandbox.issue_workspace import (
    VerificationEvidence,
    VerificationQuestion,
    VerificationResult,
    VerificationRound,
)

from issue_actions_support import (
    GitHubFixture,
    action,
    baseline_for,
    client_for,
    findings,
    issue_row,
    ready_session,
    remote_with_main,
    service_for,
    start,
)

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def baseline(tmp_path):
    remote, work, first = remote_with_main(tmp_path)
    return baseline_for(tmp_path, remote), work, first


def test_reviewed_actions_view_is_exact_and_verification_never_mutates(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client,
        store,
        fixture,
        baseline=adapter,
        result=findings(
            close_comment="Close because the endpoint already exists.",
            proposed_title="Updated title",
        ),
    )

    assert session["reviewed_actions"] == {
        "close_comment": "Close because the endpoint already exists.",
        "update_title": "Updated title",
        "update_body": None,
        "stale": False,
        "stale_reason": None,
    }
    assert session["stale"] is False
    assert fixture.mutation_calls() == []


def test_close_posts_the_displayed_explanation_and_retry_is_idempotent(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)

    response = action(client, session, {"action": "close"})

    assert response.status_code == 200, response.text
    outcome = response.json()
    assert outcome["receipt"]["state"] == "closed"
    assert outcome["applied"] is True
    assert fixture.issue["state"] == "closed"
    assert len(fixture.comments) == 1
    comment = fixture.comment_bodies()[0]
    assert comment.startswith("The feature is already implemented on main.")
    assert "<!-- software-factory-issue-action:" in comment
    assert [call[0] for call in fixture.mutation_calls()] == ["POST", "PATCH"]

    retry = action(client, session, {"action": "close"})

    assert retry.status_code == 200, retry.text
    assert retry.json()["receipt"]["state"] == "closed"
    assert retry.json()["applied"] is False
    assert len(fixture.comments) == 1
    reloaded = client.get(f"/api/issue-workspace/sessions/{session['id']}").json()
    assert reloaded["action_receipts"][-1]["state"] == "closed"


def test_operator_supplied_close_comment_is_the_exact_closing_comment(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)

    response = action(
        client,
        session,
        {"action": "close", "comment": "Reviewed operator explanation."},
    )

    assert response.status_code == 200, response.text
    assert fixture.comment_bodies()[0].startswith("Reviewed operator explanation.\n")


def test_close_rejects_a_missing_explanation_without_mutation(tmp_path, baseline):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client, store, fixture, baseline=adapter, result=findings(close_comment=None)
    )

    response = action(client, session, {"action": "close"})

    assert response.status_code == 400
    assert "explanation" in response.json()["detail"].lower()
    assert fixture.mutation_calls() == []


def test_update_applies_only_supplied_fields_and_retry_is_idempotent(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client,
        store,
        fixture,
        baseline=adapter,
        result=findings(
            close_comment=None,
            proposed_title="Reviewed title",
            proposed_body="Reviewed body",
        ),
    )
    assert session["reviewed_actions"]["update_title"] == "Reviewed title"
    assert session["reviewed_actions"]["update_body"] == "Reviewed body"

    response = action(
        client, session, {"action": "update", "title": "Operator reviewed title"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["receipt"]["state"] == "update_applied"
    assert fixture.issue["title"] == "Operator reviewed title"
    assert fixture.issue["body"] == "Full body"
    patches = [call for call in fixture.mutation_calls() if call[0] == "PATCH"]
    assert [call[2] for call in patches] == [{"title": "Operator reviewed title"}]

    retry = action(
        client, session, {"action": "update", "title": "Operator reviewed title"}
    )

    assert retry.status_code == 200, retry.text
    assert retry.json()["applied"] is False
    assert len([call for call in fixture.mutation_calls() if call[0] == "PATCH"]) == 1


def test_update_without_fields_applies_the_reviewed_proposal(tmp_path, baseline):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client,
        store,
        fixture,
        baseline=adapter,
        result=findings(
            close_comment=None, proposed_title="Proposed", proposed_body="Body"
        ),
    )

    response = action(client, session, {"action": "update"})

    assert response.status_code == 200, response.text
    assert fixture.issue["title"] == "Proposed"
    assert fixture.issue["body"] == "Body"


def test_update_rejects_noop_empty_and_unrelated_fields(tmp_path, baseline):
    adapter, _work, _first = baseline
    fixture = GitHubFixture(issue=issue_row(title="Proposed", body="Body"))
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client,
        store,
        fixture,
        baseline=adapter,
        result=findings(
            close_comment=None, proposed_title="Proposed", proposed_body="Body"
        ),
    )
    expected = session["issue_version"]["fingerprint"]

    noop = client.post(
        f"/api/issue-workspace/sessions/{session['id']}/actions",
        json={"action": "update", "expected_version": expected},
    )
    empty = client.post(
        f"/api/issue-workspace/sessions/{session['id']}/actions",
        json={
            "action": "update",
            "expected_version": expected,
            "title": "Proposed",
            "body": "Body",
        },
    )
    labels = client.post(
        f"/api/issue-workspace/sessions/{session['id']}/actions",
        json={
            "action": "update",
            "expected_version": expected,
            "title": "Changed",
            "labels": ["pwned"],
        },
    )

    assert noop.status_code == 400
    assert "does not change" in noop.json()["detail"]
    assert empty.status_code == 400
    assert "does not change" in empty.json()["detail"]
    assert labels.status_code == 422
    assert fixture.mutation_calls() == []


def test_action_requires_authentication_ready_findings_and_matching_version(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    queued = start(client)
    expected = queued["issue_version"]["fingerprint"]

    assert (
        client_for(service, auth=lambda request: False)
        .post(
            f"/api/issue-workspace/sessions/{queued['id']}/actions",
            json={"action": "close", "expected_version": expected, "comment": "x"},
        )
        .status_code
        == 403
    )
    assert (
        client.post(
            f"/api/issue-workspace/sessions/{queued['id']}/actions",
            json={"action": "close", "expected_version": expected, "comment": "x"},
        ).status_code
        == 409
    )

    ready = ready_session(client, store, fixture, baseline=adapter)
    stale = client.post(
        f"/api/issue-workspace/sessions/{ready['id']}/actions",
        json={"action": "close", "expected_version": "unknown"},
    )
    missing = client.post(
        "/api/issue-workspace/sessions/unknown/actions",
        json={"action": "close", "expected_version": expected},
    )
    service.catalog = RepositoryCatalogCache(org="acme", repos=[])
    denied = action(client, ready, {"action": "close"})

    assert stale.status_code == 409
    assert "version" in stale.json()["detail"].lower()
    assert missing.status_code == 404
    assert denied.status_code == 403
    assert fixture.mutation_calls() == []


def test_comment_posted_but_close_failed_retry_uses_one_comment_and_closes(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    fixture.fail_close = 1
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)

    partial = action(client, session, {"action": "close"})

    assert partial.status_code == 200, partial.text
    assert partial.json()["receipt"]["state"] == "comment_posted"
    assert partial.json()["partial"] is True
    assert fixture.issue["state"] == "open"
    assert len(fixture.comments) == 1

    retry = action(client, session, {"action": "close"})

    assert retry.status_code == 200, retry.text
    assert retry.json()["receipt"]["state"] == "closed"
    assert fixture.issue["state"] == "closed"
    assert len(fixture.comments) == 1


def test_update_already_applied_with_uncertain_response_reconciles_once(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    fixture.fail_update_after_apply = 1
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client, store, fixture, baseline=adapter, result=findings(close_comment=None)
    )

    response = action(
        client, session, {"action": "update", "title": "Applied despite error"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["receipt"]["state"] == "update_applied"
    assert response.json()["applied"] is True
    assert fixture.issue["title"] == "Applied despite error"
    patches = [call for call in fixture.mutation_calls() if call[0] == "PATCH"]
    assert len(patches) == 1

    retry = action(
        client, session, {"action": "update", "title": "Applied despite error"}
    )

    assert retry.status_code == 200
    assert retry.json()["applied"] is False
    assert len([call for call in fixture.mutation_calls() if call[0] == "PATCH"]) == 1


def test_verification_start_and_answers_never_mutate_github(tmp_path, baseline):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = start(client)
    fixture.calls.clear()

    read = client.get(f"/api/issue-workspace/sessions/{session['id']}")
    assert read.status_code == 200
    assert read.json()["reviewed_actions"]["stale"] is False
    assert fixture.mutation_calls() == []

    question = VerificationQuestion(
        id="r1-1", round=1, text="Proceed?", recommended_answer="Yes"
    )
    result = VerificationResult(
        recommendation="valid",
        summary="One decision remains.",
        evidence=[VerificationEvidence(file="src/app.py")],
        questions=[question],
    )
    store.update_session(
        session["id"],
        state="awaiting_answers",
        findings=result,
        rounds=[
            VerificationRound(
                index=1,
                state="awaiting",
                questions=[question],
                findings=result.model_copy(update={"questions": []}),
            )
        ],
    )
    answered = client.post(
        f"/api/issue-workspace/sessions/{session['id']}/answers",
        json={
            "round": 1,
            "answers": [{"question_id": "r1-1", "mode": "yes"}],
        },
    )

    assert answered.status_code == 200, answered.text
    assert answered.json()["state"] == "queued"
    assert fixture.mutation_calls() == []


def test_uncertain_comment_response_reconciles_without_a_duplicate(tmp_path, baseline):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    fixture.fail_comment_after_post = True
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)

    response = action(client, session, {"action": "close"})

    assert response.status_code == 200, response.text
    assert response.json()["receipt"]["state"] == "closed"
    assert len(fixture.comments) == 1
    assert fixture.issue["state"] == "closed"


def test_restart_reconciles_a_posted_comment_without_posting_it_again(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)
    version = session["issue_version"]["fingerprint"]
    marker = (
        "<!-- software-factory-issue-action:"
        f"session={session['id']};action=close;version={version} -->"
    )
    fixture.comments.append(
        {
            "id": 1,
            "body": f"Reviewed explanation.\n\n{marker}",
            "html_url": "https://example.test",
        }
    )
    receipt, _created = store.begin_receipt(
        session["id"], "close", version, {"comment": "Reviewed explanation."}, marker
    )
    store.set_receipt_state(receipt.id, "needs_verification", detail="worker restarted")
    fixture.calls.clear()

    response = action(client, session, {"action": "close"})

    assert response.status_code == 200, response.text
    assert response.json()["receipt"]["state"] == "closed"
    assert len(fixture.comments) == 1
    assert [call[0] for call in fixture.mutation_calls()] == ["PATCH"]


def test_restart_reconciles_an_already_applied_update_without_patching_again(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client, store, fixture, baseline=adapter, result=findings(close_comment=None)
    )
    version = session["issue_version"]["fingerprint"]
    fixture.issue["title"] = "Already reviewed"
    receipt, _created = store.begin_receipt(
        session["id"], "update", version, {"title": "Already reviewed"}, None
    )
    store.set_receipt_state(receipt.id, "needs_verification", detail="worker restarted")

    response = action(
        client, session, {"action": "update", "title": "Already reviewed"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["receipt"]["state"] == "update_applied"
    assert response.json()["applied"] is False
    assert fixture.mutation_calls() == []


def test_unreadable_comment_history_keeps_a_receipt_and_never_posts_blindly(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    fixture.fail_comments_read = True
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)

    failed = action(client, session, {"action": "close"})

    assert failed.status_code == 502
    assert fixture.mutation_calls() == []
    receipts = store.receipts(session["id"])
    assert receipts[-1].state == "needs_verification"

    fixture.fail_comments_read = False
    retried = action(client, session, {"action": "close"})

    assert retried.status_code == 200, retried.text
    assert retried.json()["receipt"]["state"] == "closed"
    assert len(fixture.comments) == 1
