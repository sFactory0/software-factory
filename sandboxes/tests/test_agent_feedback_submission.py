"""Agent Feedback submissions (contract section 2 and the storage in section 4): access, receipts, idempotency,
atomicity and the stored row. Field validation and the secret screen live in test_agent_feedback_validation.py."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from sandbox.agent_feedback import AgentFeedbackStore, FeedbackReport
from sandbox.factory_db import FactoryDatabase
from test_agent_feedback_support import (
    SECRET_SHAPES,
    clients,
    clock,
    count_rows,
    feedback_token,
    report_body,
    submit,
)


def test_an_empty_batch_is_an_access_check_for_a_feedback_credential(clients, feedback_token, tmp_path):
    _, sandbox = clients

    response = submit(sandbox, token=feedback_token)

    assert response.status_code == 200
    assert response.json() == {"accepted": []}
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


def test_an_empty_batch_is_accepted_from_the_operator(clients):
    operator, _ = clients

    response = submit(operator)

    assert response.status_code == 200
    assert response.json() == {"accepted": []}


def test_a_request_without_credentials_is_401(clients):
    _, sandbox = clients

    response = sandbox.post("/api/agent-feedback/submissions", json={"reports": []})

    assert response.status_code == 401


def test_an_unknown_bearer_token_is_401(clients):
    _, sandbox = clients

    response = submit(sandbox, token="0" * 32 + ".not-a-real-secret")

    assert response.status_code == 401


def test_a_created_receipt_carries_the_contract_fields(clients, feedback_token, clock):
    _, sandbox = clients
    clock["value"] = "2026-12-16T18:30:00.250000+00:00"

    response = submit(sandbox, report_body(1), token=feedback_token)

    assert response.status_code == 200, response.text
    receipt = response.json()["accepted"][0]
    assert set(receipt) == {"idempotency_key", "outcome", "report_id", "created_at", "created_at_ist"}
    assert receipt["idempotency_key"] == "feedback-key-0001"
    assert receipt["outcome"] == "created"
    assert re.fullmatch(r"afr-[0-9a-f]{12}", receipt["report_id"])
    assert receipt["created_at"] == "2026-12-16T18:30:00.250000+00:00"
    # 18:30 UTC is midnight in Asia/Kolkata (UTC+05:30), so the IST date rolls over.
    assert receipt["created_at_ist"] == "2026-12-17 00:00:00 IST"


def test_stored_times_are_utc_and_the_ist_label_is_its_offset(clients, feedback_token):
    _, sandbox = clients
    before = datetime.now(timezone.utc)

    receipt = submit(sandbox, report_body(1), token=feedback_token).json()["accepted"][0]

    after = datetime.now(timezone.utc)
    created = datetime.fromisoformat(receipt["created_at"])
    assert created.utcoffset() == timedelta(0)
    assert before <= created <= after
    # Asia/Kolkata has no daylight saving time, so IST is exactly UTC plus five hours thirty minutes.
    assert receipt["created_at_ist"] == (created + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M:%S IST")


def test_receipts_follow_the_request_order(clients, feedback_token):
    _, sandbox = clients

    response = submit(sandbox, report_body(3), report_body(1), report_body(2), token=feedback_token)

    assert [item["idempotency_key"] for item in response.json()["accepted"]] == [
        "feedback-key-0003",
        "feedback-key-0001",
        "feedback-key-0002",
    ]


def test_a_replay_returns_the_original_receipt_and_writes_nothing(clients, feedback_token, clock, tmp_path):
    _, sandbox = clients
    first = submit(sandbox, report_body(1), token=feedback_token).json()["accepted"][0]
    clock["value"] = "2026-12-16T09:00:00.000000+00:00"

    replay = submit(sandbox, report_body(1), token=feedback_token)

    assert replay.status_code == 200
    second = replay.json()["accepted"][0]
    assert second["outcome"] == "replayed"
    assert second["report_id"] == first["report_id"]
    assert second["created_at"] == first["created_at"]
    assert second["created_at_ist"] == first["created_at_ist"]
    assert count_rows(tmp_path, "agent_feedback_reports") == 1
    assert count_rows(tmp_path, "agent_feedback_receipts") == 1


def test_a_replay_is_judged_on_the_validated_content_not_its_spelling(clients, feedback_token):
    _, sandbox = clients
    submit(sandbox, report_body(1), token=feedback_token)
    # Same report: the title is padded, and observed_at names the same instant in UTC.
    respelled = report_body(1, title="   Report number 1   ", observed_at="2026-12-16T04:30:00Z")

    response = submit(sandbox, respelled, token=feedback_token)

    assert response.json()["accepted"][0]["outcome"] == "replayed"


def test_a_reused_key_with_other_content_is_409_and_persists_nothing(clients, feedback_token, tmp_path):
    _, sandbox = clients
    submit(sandbox, report_body(1), token=feedback_token)

    conflict = submit(
        sandbox, report_body(2), report_body(1, observation="A different observation."), token=feedback_token
    )

    assert conflict.status_code == 409
    assert count_rows(tmp_path, "agent_feedback_reports") == 1
    assert count_rows(tmp_path, "agent_feedback_receipts") == 1
    # Report 2 was in the refused batch, so it does not exist yet and sending it now creates it.
    fresh = submit(sandbox, report_body(2), token=feedback_token).json()["accepted"][0]
    assert fresh["outcome"] == "created"


def test_duplicates_inside_one_batch_replay_the_first_report(clients, feedback_token, tmp_path):
    _, sandbox = clients

    accepted = submit(sandbox, report_body(1), report_body(1), token=feedback_token).json()["accepted"]

    assert [item["outcome"] for item in accepted] == ["created", "replayed"]
    assert accepted[0]["report_id"] == accepted[1]["report_id"]
    assert count_rows(tmp_path, "agent_feedback_reports") == 1


def test_a_reused_key_inside_one_batch_with_other_content_is_409(clients, feedback_token, tmp_path):
    _, sandbox = clients

    response = submit(sandbox, report_body(1), report_body(1, impact="Something else entirely."), token=feedback_token)

    assert response.status_code == 409
    assert count_rows(tmp_path, "agent_feedback_reports") == 0


@pytest.mark.parametrize(
    "bad_report",
    [
        pytest.param(report_body(2, title="x" * 161), id="title-too-long"),
        pytest.param(report_body(2, evidence="token " + SECRET_SHAPES["github-token"]), id="secret-in-evidence"),
    ],
)
def test_one_refused_report_persists_nothing_from_its_batch(clients, feedback_token, tmp_path, bad_report):
    _, sandbox = clients

    response = submit(sandbox, report_body(1), bad_report, token=feedback_token)

    assert response.status_code == 422, response.text
    assert count_rows(tmp_path, "agent_feedback_reports") == 0
    assert count_rows(tmp_path, "agent_feedback_receipts") == 0


def test_a_failed_write_rolls_back_every_report_in_the_batch(tmp_path):
    store = AgentFeedbackStore(tmp_path / "factory.db")
    connection = sqlite3.connect(tmp_path / "factory.db")
    connection.executescript(
        "CREATE TRIGGER fail_second_receipt BEFORE INSERT ON agent_feedback_receipts "
        "WHEN (SELECT COUNT(*) FROM agent_feedback_receipts) >= 1 "
        "BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END;"
    )
    connection.close()
    reports = [FeedbackReport.model_validate(report_body(1)), FeedbackReport.model_validate(report_body(2))]

    with pytest.raises(sqlite3.IntegrityError):
        store.submit_batch(reports, credential_id="operator")

    assert count_rows(tmp_path, "agent_feedback_reports") == 0
    assert count_rows(tmp_path, "agent_feedback_receipts") == 0


def test_a_batch_holds_at_most_twenty_reports(clients, feedback_token, tmp_path):
    _, sandbox = clients
    twenty = [report_body(index) for index in range(1, 21)]

    accepted = submit(sandbox, *twenty, token=feedback_token)
    assert accepted.status_code == 200
    assert len(accepted.json()["accepted"]) == 20

    too_many = [report_body(index) for index in range(101, 122)]
    refused = submit(sandbox, *too_many, token=feedback_token)
    assert refused.status_code == 422
    assert count_rows(tmp_path, "agent_feedback_reports") == 20


def test_the_stored_row_is_the_validated_payload_with_its_digest(clients, feedback_token, tmp_path):
    _, sandbox = clients
    submit(sandbox, report_body(1), token=feedback_token)

    with FactoryDatabase(tmp_path / "factory.db").read() as conn:
        row = conn.execute(
            "SELECT status, triaged_at, resolution_note, credential_id, payload FROM agent_feedback_reports"
        ).fetchone()
        receipt = conn.execute("SELECT payload_sha256 FROM agent_feedback_receipts").fetchone()

    payload = json.loads(row["payload"])
    assert row["status"] == "open"
    assert row["triaged_at"] is None
    assert row["resolution_note"] is None
    assert row["credential_id"] == feedback_token.partition(".")[0]
    assert payload["idempotency_key"] == "feedback-key-0001"
    assert payload["observed_at"] == "2026-12-16T04:30:00+00:00"
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert receipt["payload_sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_the_schema_declares_the_contract_tables_index_and_status_check(clients, tmp_path):
    operator, _ = clients
    submit(operator)  # an empty batch still opens the store, which creates the schema

    with FactoryDatabase(tmp_path / "factory.db").read() as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"agent_feedback_reports", "agent_feedback_receipts"} <= tables
    assert "agent_feedback_reports_created" in indexes

    connection = sqlite3.connect(tmp_path / "factory.db")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO agent_feedback_reports(id, status, created_at, credential_id, payload) "
                "VALUES ('afr-000000000001', 'bogus', '2026-12-16T04:30:00+00:00', 'operator', '{}')"
            )
    finally:
        connection.close()
