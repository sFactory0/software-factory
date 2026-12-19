"""Agent Feedback submissions: authentication, batch issue creation, labels, body fields and partial failures."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sandbox.agent_feedback import AgentFeedbackFiler, FeedbackReport
from test_agent_feedback_support import (
    clients,
    feedback_github,
    feedback_token,
    has_table,
    report_body,
    submit,
)

pytestmark = pytest.mark.slow_sandbox


def test_an_empty_batch_is_accepted_without_contacting_github(clients, feedback_token, feedback_github):
    operator, sandbox = clients

    for response in (submit(operator), submit(sandbox, token=feedback_token)):
        assert response.status_code == 200
        assert response.json() == {"accepted": []}
    assert feedback_github.validated == []
    assert feedback_github.issues == []


def test_an_empty_batch_checks_the_feedback_action(clients):
    operator, sandbox = clients
    token = operator.post(
        "/api/sandbox-credentials", json={"repository": "example-org/my-app"}
    ).json()["credential"]

    response = submit(sandbox, token=token)

    assert response.status_code == 403


def test_a_request_without_credentials_is_401(clients):
    _, sandbox = clients

    response = sandbox.post("/api/agent-feedback/submissions", json={"reports": []})

    assert response.status_code == 401


def test_an_unknown_bearer_token_is_401(clients):
    _, sandbox = clients

    response = submit(sandbox, token="0" * 32 + ".not-a-real-secret")

    assert response.status_code == 401


def test_created_issues_are_returned_in_request_order(clients, feedback_token, feedback_github):
    _, sandbox = clients

    response = submit(sandbox, report_body(3), report_body(1), report_body(2), token=feedback_token)

    assert response.status_code == 200, response.text
    accepted = response.json()["accepted"]
    assert [item["title"] for item in accepted] == ["Report number 3", "Report number 1", "Report number 2"]
    assert [item["issue_number"] for item in accepted] == [42, 43, 44]
    assert [item["issue_url"] for item in accepted] == [
        f"https://github.com/factory-org/factory/issues/{number}" for number in (42, 43, 44)
    ]
    assert [issue["title"] for issue in feedback_github.issues] == [
        "Report number 3", "Report number 1", "Report number 2"
    ]


def test_a_problem_report_uses_bug_label_and_an_improvement_uses_enhancement(clients, feedback_token, feedback_github):
    _, sandbox = clients
    improvement = report_body(2, type="improvement_proposal")

    response = submit(sandbox, report_body(1), improvement, token=feedback_token)

    assert response.status_code == 200, response.text
    assert feedback_github.issues[0]["labels"] == ["bug", "needs-triage"]
    assert feedback_github.issues[1]["labels"] == ["enhancement", "needs-triage"]
    assert feedback_github.label_calls == [
        ("factory-org/factory", "bug"),
        ("factory-org/factory", "feature"),
    ]


def test_only_labels_present_on_the_repository_are_sent(clients, feedback_token, feedback_github):
    _, sandbox = clients
    feedback_github.available = {"bug"}

    response = submit(sandbox, report_body(1), token=feedback_token)

    assert response.status_code == 200, response.text
    assert feedback_github.issues[0]["labels"] == ["bug"]


def test_the_issue_body_carries_the_report_fields_and_provenance(clients, feedback_token, feedback_github):
    _, sandbox = clients
    report = report_body(
        1,
        type="problem_report",
        category="tooling",
        expected_behavior=None,
        observed_at="2026-12-16T10:00:00+05:30",
        provenance={
            "implementation_summary": "Filing reports as GitHub issues.",
            "target_repository": "example-org/my-app",
            "branch": "t3/file-issues",
            "source_revision": "514387f0",
            "uncommitted_changes": False,
            "pull_request_url": "https://github.com/example-org/my-app/pull/12",
            "merge_commit": "9f1c2d3e",
            "sandbox_id": "sandbox-7",
        },
    )

    response = submit(sandbox, report, token=feedback_token)

    assert response.status_code == 200, response.text
    body = feedback_github.issues[0]["body"]
    for phrase in (
        "## Observation",
        "The verifier printed nothing for forty seconds before it failed.",
        "- **Type**: Problem report",
        "- **Category**: `tooling`",
        "## Expected behavior\n_Not provided._",
        "## Suspected cause\n_Not provided._",
        "## Recommendation\n_Not provided._",
        "## Observed at\n2026-12-16T04:30:00+00:00",
        "- **Implementation**: Filing reports as GitHub issues.",
        "- **Target repository**: example-org/my-app",
        "- **Branch**: t3/file-issues",
        "- **Source revision**: 514387f0",
        "- **Uncommitted changes**: No",
        "- **Pull request**: https://github.com/example-org/my-app/pull/12",
        "- **Merge commit**: 9f1c2d3e",
        "- **Sandbox**: sandbox-7",
        f"- **Submitted with credential**: {feedback_token.partition('.')[0]}",
    ):
        assert phrase in body, f"missing from issue body: {phrase}"
    assert "idempotency" not in body.lower()


def test_the_submitting_credential_is_named_in_the_operator_submission(clients, feedback_github):
    operator, _ = clients

    response = submit(operator, report_body(1))

    assert response.status_code == 200, response.text
    assert "- **Submitted with credential**: operator" in feedback_github.issues[0]["body"]


def test_a_github_failure_after_some_issues_reports_the_accepted_ones(clients, feedback_token, feedback_github):
    _, sandbox = clients
    feedback_github.fail_after = 1

    response = submit(sandbox, report_body(1), report_body(2), token=feedback_token)

    assert response.status_code == 502, response.text
    detail = response.json()["detail"]
    assert detail["message"].startswith("GitHub returned HTTP 500")
    assert [item["title"] for item in detail["accepted"]] == ["Report number 1"]
    assert [item["issue_url"] for item in detail["accepted"]] == [
        "https://github.com/factory-org/factory/issues/42"
    ]
    assert len(feedback_github.issues) == 1


def test_an_unconfigured_github_connection_is_503(clients, feedback_token, monkeypatch):
    _, sandbox = clients
    monkeypatch.setattr(
        "sandbox.agent_feedback._routes.get_agent_feedback_filer",
        lambda: (_ for _ in ()).throw(ValueError("GitHub is not connected.")),
    )

    response = submit(sandbox, report_body(1), token=feedback_token)

    assert response.status_code == 503
    assert response.json()["detail"] == "GitHub is not connected."


def test_submission_creates_no_agent_feedback_tables(clients, feedback_token, tmp_path):
    _, sandbox = clients
    response = submit(sandbox, report_body(1), token=feedback_token)

    assert response.status_code == 200, response.text
    assert not has_table(tmp_path, "agent_feedback_reports")
    assert not has_table(tmp_path, "agent_feedback_receipts")


def test_the_removed_inbox_routes_are_gone(clients):
    operator, _ = clients

    assert operator.get("/api/agent-feedback/reports").status_code == 404
    assert operator.post(
        "/api/agent-feedback/reports/afr-000000000000/triage", json={"status": "resolved", "resolution_note": "Done."}
    ).status_code == 404
    assert operator.delete("/api/agent-feedback/reports/afr-000000000000").status_code == 404


def test_the_default_filer_uses_the_factory_repository_and_connection(monkeypatch):
    from sandbox.agent_feedback import _github as feedback_github_module

    monkeypatch.setattr("sandbox.scratchpad.resolve_github_context", lambda: ("factory-org", "runtime-token"))
    monkeypatch.setattr(
        "sandbox.projects._registry.load_registry",
        lambda: SimpleNamespace(distribution=SimpleNamespace(repository="factory-org/factory")),
    )
    created = {}

    def fake_issue_github(token):
        created["token"] = token
        return SimpleNamespace(token=token)

    monkeypatch.setattr(feedback_github_module, "IssueGitHub", fake_issue_github)

    filer = feedback_github_module.get_agent_feedback_filer()

    assert filer.repository == "factory-org/factory"
    assert filer.github.token == "runtime-token"
    assert created["token"] == "runtime-token"


def test_feedback_filer_requires_no_github_call_for_an_empty_batch(feedback_github):
    filer = AgentFeedbackFiler(feedback_github.repository, feedback_github)

    assert filer.submit_batch([], credential_id="operator") == []
    assert feedback_github.validated == []
    assert FeedbackReport.model_validate(report_body(1)).title == "Report number 1"
