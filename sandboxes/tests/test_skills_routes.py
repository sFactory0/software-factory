"""Operator-only Shared Agent Skills API routes: listing, validation, stale conflicts and auth."""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.host_api._grants import direct_route_allowed
from sandbox.skills import (
    SkillsService,
    SkillsStaleError,
    SkillsUnavailableError,
    SkillsUnconfiguredError,
    SkillsValidationError,
    snapshot_view,
)
from sandbox.skills._routes import create_router
from sandbox.config_store import CentralConfigStore
from skills_store_support import MemoryGitHub

SKILL = "---\nname: one\ndescription: First skill.\n---\n\n# One\n"


def _service(remote: MemoryGitHub | None = None) -> SkillsService:
    remote = remote or MemoryGitHub()
    store = CentralConfigStore("owner", "token", request=remote)
    defaults = {"one/SKILL.md": SKILL.encode()}
    return SkillsService(store_factory=lambda: store, defaults_loader=lambda: dict(defaults))


def _client(service: SkillsService) -> TestClient:
    app = FastAPI()
    app.include_router(create_router(lambda: service))
    return TestClient(app)


def test_list_and_commit_routes_return_the_skill_view_and_single_skill_changes():
    remote = MemoryGitHub()
    service = _service(remote)
    client = _client(service)
    listed = client.get("/api/skills")
    assert listed.status_code == 200
    body = listed.json()
    assert body["repository"] == "owner/config"
    assert body["path"] == "skills/"
    assert body["seeded"] is True
    assert body["skills"][0]["name"] == "one"
    assert body["skills"][0]["files"][0]["path"] == "skills/one/SKILL.md"
    head = body["head_sha"]

    edited = SKILL.replace("# One", "# One edited")
    committed = client.post("/api/skills/commit", json={
        "skill": "one",
        "message": "Edit skill one",
        "expected_head_sha": head,
        "changes": [{"path": "skills/one/SKILL.md", "content": edited, "deleted": False}],
    })
    assert committed.status_code == 200, committed.text
    result = committed.json()
    assert result["head_sha"] != head
    assert result["skills"][0]["files"][0]["content"] == edited
    assert result["seeded"] is False


def test_commit_rejects_invalid_or_malformed_changes_before_committing():
    remote = MemoryGitHub()
    service = _service(remote)
    client = _client(service)
    head = service.read().head_sha
    invalid = client.post("/api/skills/commit", json={
        "skill": "one",
        "message": "Invalid",
        "expected_head_sha": head,
        "changes": [{"path": "skills/one/SKILL.md", "content": "# no frontmatter\n", "deleted": False}],
    })
    assert invalid.status_code == 400
    detail = invalid.json()["detail"]
    assert detail["code"] == "skills_validation_failed"
    assert any("missing YAML frontmatter" in error for error in detail["errors"])
    assert remote.snapshot()["skills/one/SKILL.md"] == SKILL.encode()

    malformed = client.post("/api/skills/commit", json={
        "skill": "one",
        "message": "Bad",
        "expected_head_sha": head,
        "changes": [{"path": "skills/one/SKILL.md", "content": "x", "deleted": True}],
    })
    assert malformed.status_code == 400
    assert malformed.json()["detail"]["code"] == "skills_validation_failed"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (SkillsStaleError("The config repository changed since you loaded the skills."), 409, "skills_stale_conflict"),
        (SkillsUnconfiguredError("The GitHub Organization Connection is not configured."), 503, "github_connection_unavailable"),
        (SkillsUnavailableError("The config repository failed."), 502, "skills_store_unavailable"),
        (SkillsValidationError(["A commit message is required."]), 400, "skills_validation_failed"),
    ],
)
def test_routes_map_errors_to_clear_statuses_and_codes(error, status, code):
    class Failing:
        def read(self):
            raise error

        def commit(self, **kwargs):
            raise error

    client = _client(Failing())
    listed = client.get("/api/skills")
    assert listed.status_code == status
    assert listed.json()["detail"]["code"] == code
    assert listed.json()["detail"]["message"]
    committed = client.post("/api/skills/commit", json={
        "skill": "one", "message": "m", "expected_head_sha": "head",
        "changes": [{"path": "skills/one/SKILL.md", "content": "x", "deleted": False}],
    })
    assert committed.status_code == status
    assert committed.json()["detail"]["code"] == code


def test_routes_are_operator_only_and_refuse_sandbox_scopes():
    app = FastAPI()

    @app.middleware("http")
    async def mark_sandbox(request, call_next):
        if request.headers.get("X-Test-Sandbox") == "1":
            request.state.sandbox_scope = SimpleNamespace(repository_name="acme/app")
        return await call_next(request)

    app.include_router(create_router(lambda: _service()))
    client = TestClient(app)
    assert client.get("/api/skills", headers={"X-Test-Sandbox": "1"}).status_code == 403
    assert client.post("/api/skills/commit", headers={"X-Test-Sandbox": "1"}, json={
        "skill": "one", "message": "m", "expected_head_sha": "h", "changes": [],
    }).status_code == 403
    assert not direct_route_allowed("GET", "/api/skills")
    assert not direct_route_allowed("POST", "/api/skills/commit")


def test_full_backend_routes_require_dashboard_auth_and_refuse_sandbox_credentials(monkeypatch):
    from sandbox import _auth
    from sandbox.web import app

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    monkeypatch.setattr("sandbox.skills._routes.default_service", _service)
    anonymous = TestClient(app)
    assert anonymous.get("/api/skills").status_code == 401

    header = base64.b64encode(b"operator:secret").decode("ascii")
    operator = TestClient(app, headers={"Authorization": f"Basic {header}"})
    response = operator.get("/api/skills")
    assert response.status_code == 200
    assert response.json()["skills"][0]["name"] == "one"

    monkeypatch.setattr(_auth, "_sandbox_scope", lambda token: SimpleNamespace(allows=lambda action: True))
    sandbox = anonymous.get("/api/skills", headers={"Authorization": "Bearer id.secret"})
    assert sandbox.status_code == 403
    assert not _auth._scoped_path("/api/skills")
    assert not _auth._scoped_path("/api/skills/commit")
