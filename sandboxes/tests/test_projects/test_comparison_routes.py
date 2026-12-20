"""Comparison Decline, file confirmation, and record-filed routes."""

from __future__ import annotations

import io
import tarfile

import pytest
from fastapi.testclient import TestClient

from sandbox.factory_db import FactoryDatabase
from sandbox.projects import _comparison_routes
from sandbox.projects._comparison import AreaFinding, ComparisonReport, Proposal
from sandbox.projects._comparison_store import ComparisonStore
from sandbox.projects._filing import FilingDeps
from sandbox.projects._leak_guard import GuardSources
from sandbox.projects._leak_secrets import SecretValues
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._proposal_issue import filing_repository
from sandbox.projects._record_store import ProjectRecordStore
from sandbox.projects._registry import load_registry
from sandbox.web import create_app

REPO = "example-service"
PROPOSAL = "auth-rotate-sessions"


@pytest.fixture
def client(monkeypatch, tmp_path):
    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    ProjectManifestStore(records).register(REPO)
    ComparisonStore(records).save(
        REPO,
        ComparisonReport(
            compared_commit="a" * 40,
            areas=(
                AreaFinding("auth", "project-better", "The project rotates sessions."),
            ),
            proposals=(
                Proposal(
                    PROPOSAL,
                    "auth",
                    "Rotate sessions",
                    "safer-default",
                    "A password change leaves another session usable.",
                    "Every project gains a safer default.",
                ),
            ),
        ),
    )
    monkeypatch.setattr(
        _comparison_routes,
        "resolve_github_context",
        lambda: ("example-org", "token", records),
    )
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as http:
        http.auth = ("operator", "private-password")
        yield http, records


def test_decline_records_the_operator_decision(client):
    http, records = client
    response = http.post(
        f"/api/projects/{REPO}/comparison/{PROPOSAL}/decision",
        json={"decision": "declined"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "declined"
    assert (
        ComparisonStore(records).read(REPO)[1].decisions[PROPOSAL].status == "declined"
    )


def test_file_requires_the_reviewed_confirm(client):
    http, _ = client
    response = http.post(
        f"/api/projects/{REPO}/comparison/{PROPOSAL}/file",
        json={},
    )
    assert response.status_code == 409
    assert "confirm" in response.text.lower()


def test_record_filed_records_an_existing_issue_without_calling_github(client):
    http, records = client
    repository = filing_repository(load_registry())
    link = f"https://github.com/{repository}/issues/1"
    response = http.post(
        f"/api/projects/{REPO}/comparison/{PROPOSAL}/file",
        json={"record_filed": link},
    )
    assert response.status_code == 200
    assert response.json()["issue_url"] == link
    assert ComparisonStore(records).read(REPO)[1].decisions[PROPOSAL].status == "filed"


def test_preview_returns_the_exact_public_text_and_leak_check(client, monkeypatch):
    http, records = client
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tf:
        info = tarfile.TarInfo("repo/README.md")
        data = b"clean file\n"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    archive_bytes = archive.getvalue()
    monkeypatch.setattr(
        _comparison_routes,
        "default_project_record_store",
        lambda: records,
    )
    monkeypatch.setattr(
        _comparison_routes,
        "build_deps",
        lambda owner, repo, token, repository, store: FilingDeps(
            sources=GuardSources(
                project=lambda: ("a" * 40, archive_bytes),
                factory=lambda: archive_bytes,
                secrets=lambda: SecretValues(),
            ),
            create_issue=lambda *a: "",
        ),
    )
    response = http.post(f"/api/projects/{REPO}/comparison/{PROPOSAL}/preview")
    assert response.status_code == 200
    body = response.json()
    assert body["repo"] == REPO
    assert body["proposal_id"] == PROPOSAL
    assert "Rotate sessions" in body["exact_text"]
    assert len(body["sha256"]) == 64
    assert body["leak_check"]["passed"] is True
