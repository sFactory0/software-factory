"""Shared fixtures and builders for the Agent Feedback API tests: one app and a fake GitHub issue client."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from sandbox.agent_feedback import AgentFeedbackFiler
from sandbox.issues._github import GitHubFailure
from sandbox.web import create_app

OPERATOR_PASSWORD = "private-password"
PR_URL_300 = "https://github.com/" + "a" * (300 - len("https://github.com/"))
# Synthetic secret shapes, assembled at runtime so no literal credential-looking string sits in the source.
SECRET_SHAPES = {
    "github-token": "ghp" + "_" + "A" * 36,
    "aws-key-id": "AKI" + "A" + "0" * 16,
    "age-key": "AGE-SECRET-KEY-" + "A" * 26,
    "private-key-block": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "url-with-password": "https://" + "user:hunter2@" + "example.com/x",
    "sops-cipher": "ENC[AES256_" + "GCM,data:x]",
}


class FakeIssueGitHub:
    """The IssueGitHub methods the Agent Feedback filer uses, without network calls."""

    def __init__(self, available=("bug", "enhancement", "needs-triage")) -> None:
        self.available = set(available)
        self.repository = "factory-org/factory"
        self.validated: list[str] = []
        self.label_calls: list[tuple[str, str]] = []
        self.issues: list[dict] = []
        self.fail_after: int | None = None
        self.label_error: Exception | None = None

    def validate(self, repo):
        self.validated.append(repo)

    def labels(self, repo, kind):
        self.label_calls.append((repo, kind))
        if self.label_error is not None:
            raise self.label_error
        wanted = {"bug" if kind == "bug" else "enhancement", "needs-triage"}
        return sorted(wanted & self.available)

    def create_issue(self, repo, title, body, labels):
        if self.fail_after is not None and len(self.issues) >= self.fail_after:
            raise GitHubFailure(500, "GitHub returned HTTP 500. Check repository access and Issues permissions.")
        number = 42 + len(self.issues)
        created = {
            "repository": repo,
            "title": title,
            "body": body,
            "labels": list(labels),
            "number": number,
            "html_url": f"https://github.com/{repo}/issues/{number}",
        }
        self.issues.append(created)
        return {"number": number, "html_url": created["html_url"]}


@pytest.fixture
def feedback_github() -> FakeIssueGitHub:
    return FakeIssueGitHub()


@pytest.fixture
def clients(monkeypatch, feedback_github):
    """An operator client (Basic login) and a sandbox client (no login, bearer headers per request)."""
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", OPERATOR_PASSWORD)
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    filer = AgentFeedbackFiler(feedback_github.repository, feedback_github)
    monkeypatch.setattr("sandbox.agent_feedback._routes.get_agent_feedback_filer", lambda: filer)
    app = create_app()
    with TestClient(app) as operator:
        operator.auth = ("operator", OPERATOR_PASSWORD)
        with TestClient(app) as sandbox:
            yield operator, sandbox


@pytest.fixture
def feedback_token(clients) -> str:
    """A feedback-only sandbox credential, issued through the real operator route."""
    operator, _ = clients
    response = operator.post("/api/sandbox-credentials", json={"repository": None, "actions": ["agent-feedback"]})
    assert response.status_code == 201, response.text
    return response.json()["credential"]


def report_body(index: int = 1, **overrides) -> dict:
    """A valid problem report, numbered so each one has its own title."""
    report = {
        "type": "problem_report",
        "category": "tooling",
        "title": f"Report number {index}",
        "observation": "The verifier printed nothing for forty seconds before it failed.",
        "expected_behavior": "The verifier reports its first result within a few seconds.",
        "impact": "Every verification run loses several minutes before any result appears.",
        "suspected_cause": None,
        "evidence": "Timed run: the verifier exited after 41 seconds with no output.",
        "recommendation": None,
        "observed_at": "2026-12-16T10:00:00+05:30",
        "provenance": {
            "implementation_summary": "Wiring the agent feedback API into the factory backend.",
            "target_repository": "example-org/my-app",
            "branch": "t3/agent-feedback-issues",
            "source_revision": "514387f0",
            "uncommitted_changes": True,
            "pull_request_url": None,
            "merge_commit": None,
            "sandbox_id": "sandbox-7",
        },
    }
    report.update(overrides)
    return report


def provenance_body(report: dict, **changes) -> dict:
    """The same report with some provenance fields replaced."""
    return {**report, "provenance": {**report["provenance"], **changes}}


def submit(client: TestClient, *reports: dict, token: str | None = None):
    """POST a batch; the operator client sends its Basic login, a sandbox sends its bearer token."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/api/agent-feedback/submissions", json={"reports": list(reports)}, headers=headers)


def has_table(tmp_path, table: str) -> bool:
    """Whether the test state database holds a table; a missing database holds none."""
    path = tmp_path / "factory.db"
    if not path.exists():
        return False
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        return row is not None
    finally:
        connection.close()
