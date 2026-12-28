"""A Development Sandbox credential reaches only its own repository environment records, never the Dashboard."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from sandbox.factory_db import FactoryDatabase
from sandbox.environment_records import _record_routes
from sandbox.environment_records._record_store import ProjectRecordStore
from sandbox.sandbox_credentials import _routes as credential_routes
from sandbox.sandbox_credentials._store import SandboxCredentialStore
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def harness(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    database = FactoryDatabase(tmp_path / "factory.db")
    credentials = SandboxCredentialStore(database)
    records = ProjectRecordStore(database)
    monkeypatch.setattr(credential_routes, "_store", lambda: credentials)
    monkeypatch.setattr(
        "sandbox.sandbox_credentials._store.default_sandbox_credential_store",
        lambda: credentials,
    )
    monkeypatch.setattr(_record_routes, "_store", lambda: records)
    with TestClient(create_app()) as operator:
        operator.auth = ("operator", "private-password")
        with TestClient(create_app()) as sandbox:
            yield operator, sandbox, records


def _issue(operator: TestClient, repository: str = "example-org/my-app") -> dict:
    response = operator.post(
        "/api/sandbox-credentials", json={"repository": repository}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _write(operator: TestClient, path: str, content: bytes) -> None:
    response = operator.put(
        f"/api/project-records/{path}",
        json={"content": base64.b64encode(content).decode("ascii")},
    )
    assert response.status_code == 200, response.text


def test_scoped_credential_reads_its_own_project_records_only(harness):
    operator, sandbox, _ = harness
    _write(operator, "env/my-app/default.env", b"mine")
    _write(operator, "env/other-app/default.env", b"theirs")
    removed = operator.put(
        "/api/project-records/projects/my-app/features.yml",
        json={"content": base64.b64encode(b"removed").decode("ascii")},
    )
    assert removed.status_code == 400
    token = _issue(operator)["credential"]
    headers = {"Authorization": f"Bearer {token}"}

    own = sandbox.get("/api/project-records/env/my-app/default.env", headers=headers)
    other = sandbox.get("/api/project-records/env/other-app/default.env", headers=headers)
    tree = sandbox.get("/api/project-records/tree", headers=headers)
    roots = sandbox.get("/api/project-records", params={"directory": "env"}, headers=headers)
    removed_route = sandbox.get("/api/project-records/projects/my-app/features.yml", headers=headers)

    assert own.status_code == 200
    assert base64.b64decode(own.json()["content"]) == b"mine"
    assert other.status_code == 403
    assert removed_route.status_code in (400, 403)
    assert {entry["path"] for entry in tree.json()["entries"]} == {"env/my-app/default.env"}
    assert roots.json()["entries"] == [{"name": "my-app", "type": "dir"}]


def test_scoped_credential_cannot_reach_dashboard_or_import(harness):
    operator, sandbox, _ = harness
    token = _issue(operator)["credential"]
    headers = {"Authorization": f"Bearer {token}"}

    assert sandbox.get("/api/settings", headers=headers).status_code == 403
    assert sandbox.get("/api/config-records", params={"directory": "raw"}, headers=headers).status_code in (401, 403)
    assert sandbox.get(f"/api/config-records/factory-host/known_hosts", headers=headers).status_code in (401, 403)
    assert sandbox.get("/api/project-records/import", headers=headers).status_code == 403
    assert sandbox.get(
        "/api/sandbox-credentials", headers=headers
    ).status_code == 403


def test_revoked_credential_is_refused(harness):
    operator, sandbox, _ = harness
    issued = _issue(operator)
    headers = {"Authorization": f"Bearer {issued['credential']}"}

    revoked = operator.delete(f"/api/sandbox-credentials/{issued['id']}")
    after = sandbox.get("/api/project-records/tree", headers=headers)

    assert revoked.status_code == 204
    assert after.status_code == 401


def test_local_launch_mints_a_credential_for_the_target_repository(monkeypatch, tmp_path):
    from sandbox.sandbox_credentials import _launch

    store = SandboxCredentialStore(FactoryDatabase(tmp_path / "factory.db"))
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example.com")
    monkeypatch.delenv("FACTORY_LOCAL_FACTORY", raising=False)
    monkeypatch.setattr(
        "sandbox.sandbox_credentials._store.default_sandbox_credential_store",
        lambda: store,
    )

    env = _launch.mint_launch_credential(
        "example-org/my-app", {"FACTORY_BACKEND_LOCAL": "1", "APPS_BASE_DOMAIN": "factory.example.com"}
    )

    # The sandbox reaches the Factory Backend through the host API origin (ADR 0200).
    assert env["FACTORY_API_URL"] == "https://api.factory.example.com"
    assert store.verify(env["FACTORY_API_TOKEN"]).repository == "example-org/my-app"
