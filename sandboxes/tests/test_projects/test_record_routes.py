"""Project Record API, import, workflow, and skill publication routes."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from sandbox.factory_db import FactoryDatabase
from sandbox.decisions import PendingDecision, compute_text_sha256, serialize_decision
from sandbox.projects import _record_routes
from sandbox.projects._record_store import ProjectRecordStore
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    monkeypatch.setattr(_record_routes, "_store", lambda: records)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client, records


def _encoded(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")


def test_record_routes_create_read_list_and_conflict(client):
    http, _records = client
    created = http.put(
        "/api/project-records/projects/my-app/features.yml",
        json={"content": _encoded(b"features")},
    )
    assert created.status_code == 200
    created.json()["sha"]

    read = http.get("/api/project-records/projects/my-app/features.yml")
    assert read.status_code == 200
    assert base64.b64decode(read.json()["content"]) == b"features"

    listed = http.get("/api/project-records", params={"directory": "projects"})
    assert listed.json()["entries"] == [{"name": "my-app", "type": "dir"}]

    stale = http.put(
        "/api/project-records/projects/my-app/features.yml",
        json={"content": _encoded(b"changed"), "expected_sha": "wrong"},
    )
    assert stale.status_code == 409

    missing = http.get("/api/project-records/projects/missing/features.yml")
    assert missing.status_code == 404


def test_record_routes_reject_disallowed_paths_and_bad_base64(client):
    http, _ = client
    assert http.get("/api/project-records/caddy/default/Caddyfile").status_code == 400
    assert http.get("/api/project-records/env/missing/default.env").status_code == 404
    assert (
        http.put(
            "/api/project-records/projects/my-app/features.yml",
            json={"content": "not base64!"},
        ).status_code
        == 400
    )


def test_record_routes_round_trip_environment_ciphertext(client):
    http, _ = client
    live = b"sops:\n  age: ENC[AES256_GCM,data:ciphertext]\n"
    created = http.put(
        "/api/project-records/env/my-app/staging.env",
        json={"content": _encoded(live)},
    )
    assert created.status_code == 200
    read = http.get("/api/project-records/env/my-app/staging.env")
    assert read.status_code == 200
    assert base64.b64decode(read.json()["content"]) == live


def test_project_inventory_and_detail_do_not_need_github(monkeypatch, tmp_path):
    from sandbox.projects import _routes
    from sandbox.projects._manifest import ProjectManifestStore

    records = ProjectRecordStore(FactoryDatabase(tmp_path / "factory.db"))
    ProjectManifestStore(records).register("my-app")
    monkeypatch.setattr(_routes, "default_project_record_store", lambda: records)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GH_ORG_NAME", raising=False)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as http:
        http.auth = ("operator", "private-password")
        listed = http.get("/api/projects")
        detail = http.get("/api/projects/my-app/detail")
    assert listed.status_code == 200
    assert listed.json()[0]["repo"] == "my-app"
    assert detail.status_code == 200
    assert detail.json()["comparison"] is None


def test_workflow_and_skill_are_published(client):
    http, _ = client
    workflow = http.get("/api/projects/workflow")
    assert workflow.status_code == 200
    payload = workflow.json()
    assert [step["title"] for step in payload["steps"]] == [
        "Connect",
        "Detect",
        "Compare",
        "Confirm",
        "Provision",
        "Integrate",
        "Verify",
    ]
    assert "flowchart TB" in payload["diagram"]

    skill = http.get("/api/projects/skill")
    assert skill.status_code == 200
    body = skill.json()
    assert body["markdown"].startswith("---")
    assert len(body["sha256"]) == 64
    assert body["source_url"].endswith("/adopt-project/SKILL.md")


def test_import_route_reports_counts(client, monkeypatch, tmp_path):
    http, _ = client
    exact = "Adopt the database feature for my-app."
    decision = PendingDecision(
        id="adopt-1",
        kind="project-feature-adoption",
        subject="my-app",
        repo="my-app",
        title="Adopt Factory Features for my-app",
        exact_text=exact,
        sha256=compute_text_sha256(exact),
        who_may_answer="operator",
        state="pending",
        created_at="2026-12-09T00:00:00Z",
    )

    class FakeConfig:
        def __init__(self, owner, token):
            self.files = {
                "projects/my-app/features.yml": b"features",
                "decisions/adopt-1.yml": serialize_decision(decision),
            }

        def read(self, path):
            from sandbox.config_store import StoredFile

            content = self.files.get(path)
            return StoredFile(path, content, f"sha-{path}") if content else None

        def list_directory(self, path):
            if path == "projects":
                return [{"name": "my-app", "type": "dir"}]
            if path == "decisions":
                return [{"name": "adopt-1.yml", "type": "file"}]
            return []

    class FakeStore:
        database = FactoryDatabase(tmp_path / "decisions.db")

    monkeypatch.setattr(_record_routes, "CentralConfigStore", FakeConfig)
    monkeypatch.setattr(_record_routes, "get_default_store", lambda: FakeStore())
    monkeypatch.setattr(_record_routes, "resolve_gh_org", lambda: "example-org")
    monkeypatch.setattr(_record_routes, "resolve_gh_token", lambda: "token")
    response = http.post("/api/project-records/import")
    assert response.status_code == 200
    assert response.json()["imported"] == 2
