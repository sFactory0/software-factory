"""One-off Agent Feedback report migration: dry run, idempotent retries, state/notes and table drop guard."""

from __future__ import annotations

import json
import sqlite3

import pytest

from sandbox.agent_feedback import FeedbackReport, compose_issue_body as api_issue_body
from scripts.migrate_agent_feedback_to_github import (
    GitHubClient,
    MigrationError,
    compose_issue_body,
    issue_body_with_marker,
    load_source_reports,
    main,
    migrate,
)

pytestmark = pytest.mark.slow_sandbox

REPO = "factory-org/factory"
REPORT_COLUMNS = (
    "CREATE TABLE agent_feedback_reports("
    "id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL, triaged_at TEXT, "
    "resolution_note TEXT, credential_id TEXT NOT NULL, payload TEXT NOT NULL);"
    "CREATE TABLE agent_feedback_receipts("
    "idempotency_key TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, report_id TEXT NOT NULL, created_at TEXT NOT NULL);"
)


def _payload(index: int = 1, **overrides) -> dict:
    payload = {
        "type": "problem_report",
        "category": "tooling",
        "title": f"Report number {index}",
        "observation": "The verifier printed nothing before it failed.",
        "expected_behavior": "The verifier reports its first result quickly.",
        "impact": "Every run loses several minutes.",
        "suspected_cause": None,
        "evidence": "Timed run showed no output.",
        "recommendation": None,
        "observed_at": "2026-12-16T04:30:00+00:00",
        "provenance": {
            "implementation_summary": "Wiring the agent feedback API.",
            "target_repository": "example-org/my-app",
            "branch": "t3/agent-feedback-issues",
            "source_revision": "514387f0",
            "uncommitted_changes": False,
            "pull_request_url": None,
            "merge_commit": None,
            "sandbox_id": "sandbox-7",
        },
    }
    payload.update(overrides)
    return payload


def seed_db(tmp_path, rows: list[dict] | None = None, *, receipts: int = 0) -> tuple[str, str]:
    path = tmp_path / "factory.db"
    connection = sqlite3.connect(path)
    connection.executescript(REPORT_COLUMNS)
    for index, row in enumerate(rows or [], 1):
        payload = row.get("payload", _payload(index))
        connection.execute(
            "INSERT INTO agent_feedback_reports(id, status, created_at, triaged_at, resolution_note, credential_id, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row.get("status", "open"),
                row.get("created_at", f"2026-12-16T04:{index:02d}:00+00:00"),
                row.get("triaged_at"),
                row.get("resolution_note"),
                row.get("credential_id", "operator"),
                json.dumps(payload),
            ),
        )
    for index in range(receipts):
        connection.execute(
            "INSERT INTO agent_feedback_receipts(idempotency_key, payload_sha256, report_id, created_at) VALUES (?, ?, ?, ?)",
            (f"key-{index}", "digest", "afr-000000000000", "2026-12-16T04:00:00+00:00"),
        )
    connection.commit()
    connection.close()
    return str(path), "row-id"  # second value keeps helpers easy to unpack if extended


class FakeGitHub:
    def __init__(self, fail_after: int | None = None, on_create=None) -> None:
        self.repository = REPO
        self.fail_after = fail_after
        self.on_create = on_create
        self.issues: dict[int, dict] = {}
        self.comments: dict[int, list[str]] = {}
        self.create_calls = 0
        self.comment_calls = 0
        self.state_calls: list[tuple[int, str, str | None]] = []

    def find_issues(self, report_ids):
        found = {}
        for number, issue in self.issues.items():
            for report_id in report_ids:
                if f"<!-- agent-feedback-report:{report_id} -->" in issue["body"]:
                    found[report_id] = self._receipt(number, issue)
        return found

    def _receipt(self, number, issue):
        return {
            "number": number,
            "html_url": issue["html_url"],
            "state": issue["state"],
            "state_reason": issue["state_reason"],
        }

    def create_issue(self, title, body, issue_type):
        if self.fail_after is not None and self.create_calls >= self.fail_after:
            raise MigrationError("GitHub returned HTTP 500 for POST /issues.")
        self.create_calls += 1
        number = 100 + len(self.issues)
        issue = {
            "title": title,
            "body": body,
            "type": issue_type,
            "state": "open",
            "state_reason": None,
            "html_url": f"https://github.com/{REPO}/issues/{number}",
        }
        self.issues[number] = issue
        self.comments[number] = []
        if self.on_create is not None:
            self.on_create(self)
        return self._receipt(number, issue)

    def issue_comments(self, number):
        return list(self.comments[number])

    def comment(self, number, body):
        self.comment_calls += 1
        self.comments[number].append(body)

    def set_state(self, number, state, state_reason):
        self.state_calls.append((number, state, state_reason))
        self.issues[number]["state"] = state
        self.issues[number]["state_reason"] = state_reason


def _tables(path: str) -> set[str]:
    connection = sqlite3.connect(path)
    try:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        connection.close()


def test_dry_run_counts_rows_without_github_contact_and_keeps_tables(tmp_path):
    path, _ = seed_db(
        tmp_path,
        [
            {"id": "afr-000000000001", "status": "open"},
            {"id": "afr-000000000002", "status": "open"},
            {"id": "afr-000000000003", "status": "resolved", "resolution_note": "Fixed."},
        ],
    )

    result = migrate(path, REPO, None, apply=False)

    assert result.applied is False
    assert result.total == 3
    assert result.counts == {"open": 2, "resolved": 1, "dismissed": 0}
    assert result.issue_urls == {}
    assert {"agent_feedback_reports", "agent_feedback_receipts"} <= _tables(path)


def test_apply_creates_issues_preserves_state_and_notes_and_drops_tables(tmp_path):
    path, _ = seed_db(
        tmp_path,
        [
            {"id": "afr-000000000001", "status": "open"},
            {
                "id": "afr-000000000002",
                "status": "resolved",
                "triaged_at": "2026-12-16T06:00:00+00:00",
                "resolution_note": "Fixed in the verifier.",
                "payload": _payload(2, type="improvement_proposal", category="test_performance"),
            },
            {
                "id": "afr-000000000003",
                "status": "dismissed",
                "triaged_at": "2026-12-16T07:00:00+00:00",
                "resolution_note": "Duplicate of an earlier report.",
            },
        ],
        receipts=1,
    )
    github = FakeGitHub()

    result = migrate(path, REPO, github, apply=True)

    assert result.applied is True
    assert result.total == 3
    assert result.issue_urls == {
        "afr-000000000001": f"https://github.com/{REPO}/issues/100",
        "afr-000000000002": f"https://github.com/{REPO}/issues/101",
        "afr-000000000003": f"https://github.com/{REPO}/issues/102",
    }
    assert result.dropped_tables == ("agent_feedback_reports", "agent_feedback_receipts")
    assert github.issues[100]["type"] == "Bug"
    assert github.issues[101]["type"] == "Feature"
    assert github.issues[102]["type"] == "Bug"
    assert github.issues[100]["state"] == "open"
    assert github.issues[101]["state"] == "closed" and github.issues[101]["state_reason"] == "completed"
    assert github.issues[102]["state"] == "closed" and github.issues[102]["state_reason"] == "not_planned"
    assert "Fixed in the verifier." in github.comments[101][0]
    assert "<!-- agent-feedback-triage:afr-000000000002 -->" in github.comments[101][0]
    assert "Duplicate of an earlier report." in github.comments[102][0]
    assert "<!-- agent-feedback-report:afr-000000000001 -->" in github.issues[100]["body"]
    assert "The verifier printed nothing before it failed." in github.issues[100]["body"]
    assert not (_tables(path) & {"agent_feedback_reports", "agent_feedback_receipts"})


def test_github_client_creation_retries_untyped_once_on_422():
    calls = []
    receipt = {
        "number": 120,
        "html_url": f"https://github.com/{REPO}/issues/120",
        "state": "open",
        "state_reason": None,
    }

    def scripted(method, path, payload, params):
        calls.append((method, path, payload, params))
        if len(calls) == 1:
            raise MigrationError("GitHub returned HTTP 422 for POST /issues.")
        return receipt

    result = GitHubClient(REPO, "token", request=scripted).create_issue("Title", "Body", "Bug")

    assert result["number"] == 120
    assert [call[:2] for call in calls] == [("POST", "/issues"), ("POST", "/issues")]
    assert calls[0][2] == {"title": "Title", "body": "Body", "type": "Bug"}
    assert calls[1][2] == {"title": "Title", "body": "Body"}
    assert calls[0][3] is None and calls[1][3] is None


def test_github_client_creation_does_not_retry_non_422_or_a_failed_untyped_retry():
    calls = []

    def forbidden(method, path, payload, params):
        calls.append(payload)
        raise MigrationError("GitHub returned HTTP 403 for POST /issues.")

    with pytest.raises(MigrationError, match="HTTP 403"):
        GitHubClient(REPO, "token", request=forbidden).create_issue("Title", "Body", "Bug")
    assert calls == [{"title": "Title", "body": "Body", "type": "Bug"}]

    calls.clear()

    def retry_fails(method, path, payload, params):
        calls.append(payload)
        status = 422 if len(calls) == 1 else 500
        raise MigrationError(f"GitHub returned HTTP {status} for POST /issues.")

    with pytest.raises(MigrationError, match="HTTP 500"):
        GitHubClient(REPO, "token", request=retry_fails).create_issue("Title", "Body", "Bug")
    assert calls == [
        {"title": "Title", "body": "Body", "type": "Bug"},
        {"title": "Title", "body": "Body"},
    ]


def test_failed_apply_keeps_tables_and_rerun_reconciles_without_duplicates(tmp_path):
    path, _ = seed_db(
        tmp_path,
        [
            {
                "id": "afr-000000000001",
                "status": "resolved",
                "triaged_at": "2026-12-16T06:00:00+00:00",
                "resolution_note": "Already fixed.",
            },
            {"id": "afr-000000000002", "status": "open"},
        ],
    )
    github = FakeGitHub(fail_after=1)

    with pytest.raises(MigrationError):
        migrate(path, REPO, github, apply=True)

    assert github.create_calls == 1
    assert {"agent_feedback_reports", "agent_feedback_receipts"} <= _tables(path)

    github.fail_after = None
    result = migrate(path, REPO, github, apply=True)

    assert result.total == 2
    assert github.create_calls == 2
    assert github.comment_calls == 1
    assert len(github.issues) == 2
    assert not (_tables(path) & {"agent_feedback_reports", "agent_feedback_receipts"})


def test_a_new_row_during_migration_blocks_the_table_drop(tmp_path):
    path, _ = seed_db(tmp_path, [{"id": "afr-000000000001", "status": "open"}])

    def add_row(_github):
        connection = sqlite3.connect(path)
        connection.execute(
            "INSERT INTO agent_feedback_reports(id, status, created_at, credential_id, payload) VALUES (?, ?, ?, ?, ?)",
            (
                "afr-000000000099",
                "open",
                "2026-12-16T09:00:00+00:00",
                "operator",
                json.dumps(_payload(99)),
            ),
        )
        connection.commit()
        connection.close()

    github = FakeGitHub(on_create=add_row)

    with pytest.raises(MigrationError, match="changed while the migration ran"):
        migrate(path, REPO, github, apply=True)

    assert {"agent_feedback_reports", "agent_feedback_receipts"} <= _tables(path)


def test_empty_legacy_tables_are_dropped_without_github_calls(tmp_path):
    path, _ = seed_db(tmp_path, [], receipts=1)
    github = FakeGitHub()

    result = migrate(path, REPO, github, apply=True)

    assert result.total == 0
    assert github.create_calls == 0
    assert result.dropped_tables == ("agent_feedback_reports", "agent_feedback_receipts")
    assert not (_tables(path) & {"agent_feedback_reports", "agent_feedback_receipts"})


def test_migration_body_matches_the_api_issue_body(tmp_path):
    payload = _payload(1)
    path, _ = seed_db(tmp_path, [{"id": "afr-000000000001", "payload": payload}])
    reports, _ = load_source_reports(path)
    report = reports[0]

    api_body = api_issue_body(FeedbackReport.model_validate(payload), credential_id="operator")

    assert compose_issue_body(report) == api_body
    assert issue_body_with_marker(report).endswith("<!-- agent-feedback-report:afr-000000000001 -->")


def test_cli_requires_a_token_for_apply_and_prints_dry_run(tmp_path, capsys, monkeypatch):
    path, _ = seed_db(tmp_path, [{"id": "afr-000000000001", "status": "open"}])
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    assert main(["--db-path", path, "--repo", REPO]) == 0
    assert "Dry run: 1 issue(s) would be created" in capsys.readouterr().out
    assert main(["--db-path", path, "--repo", REPO, "--apply"]) == 1
    assert "Migration failed" in capsys.readouterr().err
    assert "agent_feedback_reports" in _tables(path)
