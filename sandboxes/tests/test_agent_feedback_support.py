"""Shared fixtures and builders for the Agent Feedback tests: one application with an operator and a sandbox client.

Every test module imports what it needs from here. Nothing in this module is a test.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sandbox.factory_db import FactoryDatabase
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


@pytest.fixture
def clients(monkeypatch):
    """An operator client (Basic login) and a sandbox client (no login, bearer headers per request)."""
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", OPERATOR_PASSWORD)
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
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


@pytest.fixture
def clock(monkeypatch) -> dict:
    """A controllable UTC clock for the created_at stamps of new reports."""
    now = {"value": "2026-12-16T04:30:00.000000+00:00"}
    monkeypatch.setattr("sandbox.agent_feedback._store.utc_now_iso", lambda: now["value"])
    return now


@pytest.fixture
def sequential_ids(monkeypatch):
    """Report ids that increase with submission order, so the id tie-break has a known answer."""
    counter = iter(range(1, 10_000))
    monkeypatch.setattr("sandbox.agent_feedback._store._new_report_id", lambda conn: f"afr-{next(counter):012x}")


def report_body(index: int = 1, **overrides) -> dict:
    """A valid problem report, numbered so each one has its own idempotency key and title."""
    report = {
        "idempotency_key": f"feedback-key-{index:04d}",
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
            "implementation_summary": "Wiring the agent feedback inbox into the factory backend.",
            "target_repository": "example-org/my-app",
            "branch": "t3/agent-feedback-inbox",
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


def submit_one(sandbox: TestClient, token: str, report: dict) -> str:
    """Submit one report with a sandbox credential and return its report id."""
    response = submit(sandbox, report, token=token)
    assert response.status_code == 200, response.text
    return response.json()["accepted"][0]["report_id"]


def count_rows(tmp_path, table: str) -> int:
    """Rows in a table. A table that was never created holds nothing persisted."""
    with FactoryDatabase(tmp_path / "factory.db").read() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is None:
            return 0
        return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def inbox_page(operator: TestClient, page: int | None = None) -> dict:
    params = {} if page is None else {"page": page}
    response = operator.get("/api/agent-feedback/reports", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def triage(operator: TestClient, report_id: str, status: str, note: str = "Checked and handled."):
    return operator.post(
        f"/api/agent-feedback/reports/{report_id}/triage", json={"status": status, "resolution_note": note}
    )
