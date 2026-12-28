"""Environment Record API: env-only read/write/list/tree/bundle, import, and removed Project routes."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from sandbox.environment_records import _record_routes
from sandbox.environment_records._record_store import ProjectRecordStore
from sandbox.factory_db import FactoryDatabase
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


def test_record_routes_create_read_list_tree_and_conflict(client):
    http, _records = client
    created = http.put(
        "/api/project-records/env/my-app/staging.env",
        json={"content": _encoded(b"ciphertext")},
    )
    assert created.status_code == 200

    read = http.get("/api/project-records/env/my-app/staging.env")
    assert read.status_code == 200
    assert base64.b64decode(read.json()["content"]) == b"ciphertext"

    listed = http.get("/api/project-records", params={"directory": "env"})
    assert listed.json()["entries"] == [{"name": "my-app", "type": "dir"}]
    tree = http.get("/api/project-records/tree")
    assert [entry["path"] for entry in tree.json()["entries"]] == ["env/my-app/staging.env"]

    stale = http.put(
        "/api/project-records/env/my-app/staging.env",
        json={"content": _encoded(b"changed"), "expected_sha": "wrong"},
    )
    assert stale.status_code == 409

    missing = http.get("/api/project-records/env/missing/default.env")
    assert missing.status_code == 404


@pytest.mark.parametrize("path", [
    "projects/my-app/features.yml",
    "projects/my-app/comparison.yml",
    "projects/my-app/vercel.yml",
    "env/my-app/features.yml",
    "env/my-app/comparison.yml",
    "env/my-app/vercel.yml",
    "caddy/default/Caddyfile",
])
def test_record_routes_reject_retired_and_non_env_paths(client, path):
    http, _ = client
    assert http.get(f"/api/project-records/{path}").status_code in (400, 403)
    assert http.put(f"/api/project-records/{path}", json={"content": _encoded(b"x")}).status_code in (400, 403)
    assert http.request("DELETE", f"/api/project-records/{path}", json={"expected_sha": "sha"}).status_code in (400, 403)


@pytest.mark.parametrize("path", [
    "projects/my-app/features.yml",
    "env/my-app/features.yml",
    "env/my-app/comparison.yml",
    "env/my-app/vercel.yml",
])
def test_operator_paths_stay_rejected_with_the_secrets_store_enabled(client, monkeypatch, path):
    from sandbox.secrets_store import _records as secrets_records

    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")

    def refuse(*args, **kwargs):
        raise AssertionError("the Secrets Store must not be called for a retired record path")

    monkeypatch.setattr(secrets_records, "stored_read", refuse)
    monkeypatch.setattr(secrets_records, "stored_write", refuse)
    monkeypatch.setattr(secrets_records, "stored_delete", refuse)
    http, _ = client
    assert http.get(f"/api/project-records/{path}").status_code == 400
    assert http.put(f"/api/project-records/{path}", json={"content": _encoded(b"x")}).status_code == 400
    assert http.request("DELETE", f"/api/project-records/{path}", json={"expected_sha": "sha"}).status_code == 400


def test_record_routes_reject_bad_base64_and_non_env_listing(client):
    http, _ = client
    assert http.put("/api/project-records/env/my-app/default.env", json={"content": "not base64!"}).status_code == 400
    assert http.get("/api/project-records", params={"directory": "projects"}).status_code == 400


def test_removed_projects_routes_are_404(client):
    http, _ = client
    for path in (
        "/api/projects",
        "/api/projects/my-app",
        "/api/projects/my-app/detail",
        "/api/projects/my-app/status",
        "/api/projects/workflow",
        "/api/projects/skill",
    ):
        assert http.get(path).status_code == 404, path
    for path in (
        "/api/projects/connect",
        "/api/projects/my-app/detect",
        "/api/projects/my-app/adoption/preview",
        "/api/projects/my-app/provision",
        "/api/projects/my-app/launch-integration",
        "/api/projects/my-app/vercel",
    ):
        assert http.post(path, json={}).status_code == 404, path


def test_import_route_copies_env_only_and_leaves_projects_rows_untouched(client, monkeypatch):
    http, records = client

    class FakeConfig:
        def __init__(self, owner, token):
            self.files = {
                "projects/my-app/features.yml": b"features",
                "env/my-app/default.env": b"env-ciphertext",
            }

        def read(self, path):
            from sandbox.config_store import StoredFile

            content = self.files.get(path)
            return StoredFile(path, content, f"sha-{path}") if content else None

        def list_directory(self, path):
            if path == "env":
                return [{"name": "my-app", "type": "dir"}]
            if path == "env/my-app":
                return [{"name": "default.env", "type": "file"}]
            if path == "projects":
                return [{"name": "my-app", "type": "dir"}]
            return []

        def list_tree(self):
            return [{"path": path, "type": "blob"} for path in self.files]

    from sandbox.factory_records._store import RECORD_TABLE
    with records.database.transaction() as conn:
        conn.execute(
            f"INSERT INTO {RECORD_TABLE} (path, content, sha, updated_at) VALUES (?, ?, ?, ?)",
            ("projects/my-app/features.yml", b"kept-features", "sha-kept", "2026-01-01T00:00:00+00:00"),
        )
    monkeypatch.setattr(_record_routes, "CentralConfigStore", FakeConfig)
    monkeypatch.setattr(_record_routes, "resolve_gh_org", lambda: "example-org")
    monkeypatch.setattr(_record_routes, "resolve_gh_token", lambda: "token")
    monkeypatch.setattr(_record_routes, "default_config_record_store", lambda: _EmptyConfigRecords())
    response = http.post("/api/project-records/import")
    assert response.status_code == 200
    assert response.json()["imported"] == 1
    assert response.json()["conflicts"] == []
    assert records.read("env/my-app/default.env").content == b"env-ciphertext"
    with records.database.read() as conn:
        kept = conn.execute(
            f"SELECT content FROM {RECORD_TABLE} WHERE path = ?", ("projects/my-app/features.yml",)
        ).fetchone()
    assert bytes(kept["content"]) == b"kept-features"
    with pytest.raises(ValueError):
        records.read_legacy("projects/my-app/features.yml")


class _EmptyConfigRecords:
    def import_from(self, config):
        from sandbox.factory_records import ImportReport

        return ImportReport()


def test_the_import_route_rejects_sandbox_credentials(client, monkeypatch):
    http, _ = client
    monkeypatch.setattr(_record_routes, "sandbox_scope", lambda request: object())
    assert http.post("/api/project-records/import").status_code == 403


class _RetireStoreClient:
    def __init__(self, records_by_repository):
        self.records_by_repository = records_by_repository
        self.requested: list[str] = []

    def records(self, repository):
        self.requested.append(repository)
        return list(self.records_by_repository.get(repository, []))

    def close(self):
        pass


def _seed_two_repositories_with_secrets_store_enabled(monkeypatch, records):
    from sandbox import secrets_store

    monkeypatch.delenv("SECRETS_STORE_ENABLED", raising=False)
    records.write("env/my-app/default.env", b"my-app-ciphertext", "Seed environment record")
    records.write("env/other-app/default.env", b"other-ciphertext", "Seed environment record")
    monkeypatch.setenv("SECRETS_STORE_ENABLED", "1")
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    fake = _RetireStoreClient({
        "acme/my-app": [{"kind": "env", "name": "default.env", "revision": 1}],
        "acme/other-app": [{"kind": "env", "name": "default.env", "revision": 1}],
    })
    monkeypatch.setattr(secrets_store, "open_client", lambda environ=None: fake)
    return fake


def test_retire_env_deletes_only_the_selected_repository_for_an_agent_session(client, monkeypatch):
    from sandbox import _auth

    http, records = client
    fake = _seed_two_repositories_with_secrets_store_enabled(monkeypatch, records)
    monkeypatch.setattr(_auth, "_agent_session_scope", lambda token: object())

    response = http.post(
        "/api/project-records/retire-env",
        json={"repository": "my-app"},
        headers={"X-Agent-Session": "session-token"},
    )

    assert response.status_code == 200
    assert response.json() == {"retired": 1}
    assert fake.requested == ["acme/my-app"]
    assert records.read_legacy("env/my-app/default.env") is None
    assert records.read_legacy("env/other-app/default.env").content == b"other-ciphertext"


def test_retire_env_requires_one_repository_name(client, monkeypatch):
    http, _ = client
    _seed_two_repositories_with_secrets_store_enabled(monkeypatch, client[1])

    missing = http.post("/api/project-records/retire-env", json={})
    blank = http.post("/api/project-records/retire-env", json={"repository": ""})
    qualified = http.post("/api/project-records/retire-env", json={"repository": "acme/my-app"})
    traversal = http.post("/api/project-records/retire-env", json={"repository": ".."})

    assert missing.status_code == 422
    assert blank.status_code == 400
    assert qualified.status_code == 400
    assert traversal.status_code == 400


def test_retire_env_refuses_sandbox_credentials(client, monkeypatch):
    http, _ = client
    monkeypatch.setattr(_record_routes, "sandbox_scope", lambda request: object())

    response = http.post("/api/project-records/retire-env", json={"repository": "my-app"})

    assert response.status_code == 403
    assert response.json()["detail"] == "A sandbox credential cannot retire environment records."
