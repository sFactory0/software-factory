"""Freshness guards for reviewed Issue actions."""

from __future__ import annotations

import pytest

from issue_actions_support import (
    GitHubFixture,
    action,
    advance_main,
    baseline_for,
    client_for,
    findings,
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


def test_changed_issue_fingerprint_blocks_close_marks_stale_and_keeps_findings(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)
    fixture.issue["title"] = "Changed by someone else"

    response = action(client, session, {"action": "close"})

    assert response.status_code == 409
    assert "Issue changed" in response.json()["detail"]
    assert fixture.issue["state"] == "open"
    assert fixture.mutation_calls() == []

    refreshed = client.get(f"/api/issue-workspace/sessions/{session['id']}").json()
    assert refreshed["stale"] is True
    assert "Issue changed" in refreshed["stale_reason"]
    assert refreshed["findings"]["summary"] == "Reviewed findings."
    assert refreshed["reviewed_actions"]["stale"] is True
    assert refreshed["reviewed_actions"]["close_comment"].startswith(
        "The feature is already implemented"
    )


def test_changed_issue_fingerprint_never_overwrites_customer_content(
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
            close_comment=None, proposed_title="Agent title", proposed_body="Agent body"
        ),
    )
    fixture.issue["title"] = "Customer title"
    fixture.issue["body"] = "Customer body"

    response = action(client, session, {"action": "update", "title": "Agent title"})

    assert response.status_code == 409
    assert fixture.issue["title"] == "Customer title"
    assert fixture.issue["body"] == "Customer body"
    assert fixture.mutation_calls() == []
    stored = store.require(session["id"])
    assert stored.stale is True
    assert stored.findings is not None


def test_changed_main_blocks_update_and_marks_stale_without_mutation(
    tmp_path, baseline
):
    adapter, work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(
        client,
        store,
        fixture,
        baseline=adapter,
        result=findings(close_comment=None, proposed_title="Reviewed title"),
    )
    advance_main(work)

    response = action(client, session, {"action": "update", "title": "Reviewed title"})

    assert response.status_code == 409
    assert "main branch changed" in response.json()["detail"]
    assert fixture.mutation_calls() == []
    refreshed = client.get(f"/api/issue-workspace/sessions/{session['id']}").json()
    assert refreshed["stale"] is True
    assert "main branch changed" in refreshed["stale_reason"]
    assert refreshed["action_receipts"] == []


def test_stale_session_rejects_a_later_request_even_after_content_returns(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)
    original = fixture.issue["title"]
    fixture.issue["title"] = "Transient change"
    assert action(client, session, {"action": "close"}).status_code == 409
    fixture.issue["title"] = original

    again = action(client, session, {"action": "close"})

    assert again.status_code == 409
    assert "stale" in again.json()["detail"].lower()
    assert fixture.mutation_calls() == []


def test_a_new_verification_session_clears_the_stale_flag_and_reviews_again(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)
    fixture.issue["title"] = "Changed before refresh"
    assert action(client, session, {"action": "close"}).status_code == 409

    fresh = start(client)

    assert fresh["id"] != session["id"]
    assert fresh["issue_version"]["title"] == "Changed before refresh"
    assert fresh["stale"] is False
    assert fresh["reviewed_actions"]["stale"] is False
    assert fresh["findings"] is None


def test_stale_expected_version_is_rejected_before_any_github_mutation(
    tmp_path, baseline
):
    adapter, _work, _first = baseline
    fixture = GitHubFixture()
    service, store = service_for(tmp_path, fixture, baseline=adapter)
    client = client_for(service)
    session = ready_session(client, store, fixture, baseline=adapter)
    fixture.calls.clear()

    response = client.post(
        f"/api/issue-workspace/sessions/{session['id']}/actions",
        json={"action": "close", "expected_version": "reviewed-somewhere-else"},
    )

    assert response.status_code == 409
    assert fixture.mutation_calls() == []
    assert (
        client.get(f"/api/issue-workspace/sessions/{session['id']}").json()["stale"]
        is False
    )
