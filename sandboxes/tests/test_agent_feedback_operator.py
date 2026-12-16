"""The Agent Feedback Inbox API (contract section 3): paging, compare-and-set triage, deletion and operator-only access."""

from __future__ import annotations

import pytest

from test_agent_feedback_support import (
    clients,
    clock,
    count_rows,
    feedback_token,
    inbox_page,
    report_body,
    sequential_ids,
    submit,
    submit_one,
    triage,
)

VIEW_KEYS = {
    "id", "type", "category", "title", "status", "observation", "expected_behavior", "impact",
    "suspected_cause", "evidence", "recommendation", "observed_at", "provenance", "credential_id",
    "created_at", "created_at_ist", "triaged_at", "resolution_note",
}


# Access: the inbox and its actions are operator-only.


def test_the_inbox_is_refused_to_a_sandbox_credential_and_to_anonymous_callers(clients, feedback_token):
    _, sandbox = clients

    as_sandbox = sandbox.get("/api/agent-feedback/reports", headers={"Authorization": f"Bearer {feedback_token}"})
    anonymous = sandbox.get("/api/agent-feedback/reports")

    assert as_sandbox.status_code == 403
    assert anonymous.status_code == 401


def test_a_sandbox_credential_cannot_triage_or_delete(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))
    headers = {"Authorization": f"Bearer {feedback_token}"}

    triaged = sandbox.post(
        f"/api/agent-feedback/reports/{report_id}/triage",
        json={"status": "resolved", "resolution_note": "Not for a sandbox."},
        headers=headers,
    )
    deleted = sandbox.delete(f"/api/agent-feedback/reports/{report_id}", headers=headers)

    assert triaged.status_code == 403
    assert deleted.status_code == 403
    assert inbox_page(operator)["reports"][0]["status"] == "open"


# Paging.


def test_an_empty_inbox_has_no_pages(clients):
    operator, _ = clients

    assert inbox_page(operator) == {"page": 1, "page_size": 3, "total": 0, "pages": 0, "reports": []}


def test_pages_hold_three_reports_newest_first_with_totals(clients, feedback_token, clock):
    operator, sandbox = clients
    for index in range(1, 8):
        clock["value"] = f"2026-12-16T04:{index:02d}:00.000000+00:00"
        submit_one(sandbox, feedback_token, report_body(index))

    pages = [inbox_page(operator, page) for page in (1, 2, 3, 4)]

    assert [body["page"] for body in pages] == [1, 2, 3, 4]
    assert {body["page_size"] for body in pages} == {3}
    assert {body["total"] for body in pages} == {7}
    assert {body["pages"] for body in pages} == {3}
    assert [[report["title"] for report in body["reports"]] for body in pages] == [
        ["Report number 7", "Report number 6", "Report number 5"],
        ["Report number 4", "Report number 3", "Report number 2"],
        ["Report number 1"],
        [],
    ]


def test_reports_with_one_timestamp_are_ordered_by_id_descending(clients, feedback_token, sequential_ids):
    operator, sandbox = clients
    for index in range(1, 5):
        submit_one(sandbox, feedback_token, report_body(index))

    listed = [report["id"] for page in (1, 2) for report in inbox_page(operator, page)["reports"]]

    assert listed == ["afr-000000000004", "afr-000000000003", "afr-000000000002", "afr-000000000001"]


def test_the_default_page_is_the_first(clients, feedback_token, clock):
    operator, sandbox = clients
    for index in range(1, 5):
        clock["value"] = f"2026-12-16T04:{index:02d}:00.000000+00:00"
        submit_one(sandbox, feedback_token, report_body(index))

    default = inbox_page(operator)

    assert default["page"] == 1
    assert [report["title"] for report in default["reports"]] == [
        "Report number 4",
        "Report number 3",
        "Report number 2",
    ]


@pytest.mark.parametrize("page", ["0", "-1", "abc", "1.5"])
def test_a_page_below_one_or_not_a_whole_number_is_422(clients, page):
    operator, _ = clients

    response = operator.get("/api/agent-feedback/reports", params={"page": page})

    assert response.status_code == 422


def test_a_page_far_past_the_end_is_empty_and_not_an_error(clients, feedback_token):
    operator, sandbox = clients
    submit_one(sandbox, feedback_token, report_body(1))

    body = inbox_page(operator, 10**30)

    assert body["page"] == 10**30
    assert body["reports"] == []
    assert body["total"] == 1
    assert body["pages"] == 1


# What a report shows: every field, its provenance, and who submitted it.


def test_the_view_carries_every_field_and_the_provenance(clients, feedback_token, clock):
    operator, sandbox = clients
    clock["value"] = "2026-12-16T04:30:00.000000+00:00"
    report = report_body(
        1,
        type="improvement_proposal",
        category="test_performance",
        expected_behavior=None,
        observed_at="2026-12-16T10:00:00+05:30",
        provenance={
            "implementation_summary": "Speeding up the sandbox test suite.",
            "target_repository": "example-org/my-app",
            "branch": "t3/speed-up-tests",
            "source_revision": "514387f0",
            "uncommitted_changes": False,
            "pull_request_url": "https://github.com/example-org/my-app/pull/12",
            "merge_commit": "9f1c2d3e",
            "sandbox_id": "sandbox-7",
        },
    )
    submit_one(sandbox, feedback_token, report)

    view = inbox_page(operator)["reports"][0]

    assert set(view) == VIEW_KEYS
    assert view["type"] == "improvement_proposal"
    assert view["category"] == "test_performance"
    assert view["observed_at"] == "2026-12-16T04:30:00+00:00"
    assert view["created_at"] == "2026-12-16T04:30:00.000000+00:00"
    assert view["created_at_ist"] == "2026-12-16 10:00:00 IST"
    assert view["expected_behavior"] is None
    assert view["provenance"] == report["provenance"]
    assert view["status"] == "open"
    assert view["triaged_at"] is None
    assert view["resolution_note"] is None


def test_a_report_names_the_credential_that_submitted_it(clients, feedback_token):
    operator, sandbox = clients
    submit_one(sandbox, feedback_token, report_body(1))
    assert submit(operator, report_body(2)).status_code == 200

    reports = inbox_page(operator)["reports"]
    by_title = {report["title"]: report["credential_id"] for report in reports}

    assert by_title["Report number 1"] == feedback_token.partition(".")[0]
    assert by_title["Report number 2"] == "operator"


# Triage: compare-and-set from open, once only.


def test_resolving_an_open_report_records_the_trimmed_note_and_the_time(clients, feedback_token, clock):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))
    clock["value"] = "2026-12-16T06:00:00.000000+00:00"

    response = triage(operator, report_id, "resolved", note="  Fixed in the verifier.  ")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == report_id
    assert body["status"] == "resolved"
    assert body["resolution_note"] == "Fixed in the verifier."
    assert body["triaged_at"] == "2026-12-16T06:00:00.000000+00:00"
    assert inbox_page(operator)["reports"][0]["status"] == "resolved"


def test_dismissing_an_open_report_is_recorded_as_dismissed(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))

    response = triage(operator, report_id, "dismissed", note="Duplicate of an earlier report.")

    assert response.status_code == 200
    assert response.json()["status"] == "dismissed"


def test_a_report_is_triaged_only_once(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))
    assert triage(operator, report_id, "resolved", note="First answer.").status_code == 200

    again = triage(operator, report_id, "dismissed", note="Second answer.")
    same = triage(operator, report_id, "resolved", note="Third answer.")

    assert again.status_code == 409
    assert same.status_code == 409
    kept = inbox_page(operator)["reports"][0]
    assert kept["status"] == "resolved"
    assert kept["resolution_note"] == "First answer."


def test_triage_of_an_unknown_report_is_404(clients):
    operator, _ = clients

    response = triage(operator, "afr-000000000000", "resolved")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"status": "open", "resolution_note": "Still open."}, id="status-open"),
        pytest.param({"resolution_note": "No status given."}, id="status-missing"),
        pytest.param({"status": "resolved", "resolution_note": ""}, id="note-empty"),
        pytest.param({"status": "resolved", "resolution_note": "   "}, id="note-blank"),
        pytest.param({"status": "resolved", "resolution_note": "n" * 2001}, id="note-2001"),
        pytest.param({"status": "resolved", "resolution_note": "Note.", "extra": 1}, id="unknown-field"),
        pytest.param({"status": "resolved", "resolution_note": "ghp_" + "A" * 36}, id="secret-in-note"),
    ],
)
def test_an_invalid_triage_is_422_and_leaves_the_report_open(clients, feedback_token, body):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))

    response = operator.post(f"/api/agent-feedback/reports/{report_id}/triage", json=body)

    assert response.status_code == 422, response.text
    assert inbox_page(operator)["reports"][0]["status"] == "open"


def test_a_resolution_note_of_two_thousand_characters_is_accepted(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))

    response = triage(operator, report_id, "resolved", note="n" * 2000)

    assert response.status_code == 200
    assert len(response.json()["resolution_note"]) == 2000


# Deletion: the report row goes; its receipt stays, so a retry never recreates it.


def test_delete_removes_the_report_and_keeps_its_receipt(clients, feedback_token, tmp_path):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))

    response = operator.delete(f"/api/agent-feedback/reports/{report_id}")

    assert response.status_code == 200
    assert response.json() == {"id": report_id, "deleted": True}
    assert inbox_page(operator) == {"page": 1, "page_size": 3, "total": 0, "pages": 0, "reports": []}
    assert count_rows(tmp_path, "agent_feedback_reports") == 0
    assert count_rows(tmp_path, "agent_feedback_receipts") == 1


def test_a_retry_after_delete_replays_and_never_recreates_the_report(clients, feedback_token, tmp_path):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))
    assert operator.delete(f"/api/agent-feedback/reports/{report_id}").status_code == 200

    retry = submit(sandbox, report_body(1), token=feedback_token)

    assert retry.status_code == 200
    receipt = retry.json()["accepted"][0]
    assert receipt["outcome"] == "replayed"
    assert receipt["report_id"] == report_id
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


def test_deleting_one_report_keeps_the_others_in_order(clients, feedback_token, clock):
    operator, sandbox = clients
    ids = []
    for index in range(1, 4):
        clock["value"] = f"2026-12-16T04:{index:02d}:00.000000+00:00"
        ids.append(submit_one(sandbox, feedback_token, report_body(index)))

    assert operator.delete(f"/api/agent-feedback/reports/{ids[1]}").status_code == 200

    listed = [report["title"] for report in inbox_page(operator)["reports"]]
    assert listed == ["Report number 3", "Report number 1"]


def test_deleting_an_unknown_or_already_deleted_report_is_404(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))

    first = operator.delete(f"/api/agent-feedback/reports/{report_id}")
    second = operator.delete(f"/api/agent-feedback/reports/{report_id}")
    unknown = operator.delete("/api/agent-feedback/reports/afr-000000000000")

    assert first.status_code == 200
    assert second.status_code == 404
    assert unknown.status_code == 404


def test_triage_of_a_deleted_report_is_404(clients, feedback_token):
    operator, sandbox = clients
    report_id = submit_one(sandbox, feedback_token, report_body(1))
    operator.delete(f"/api/agent-feedback/reports/{report_id}")

    response = triage(operator, report_id, "resolved")

    assert response.status_code == 404
