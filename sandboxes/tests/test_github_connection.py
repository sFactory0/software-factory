"""GitHub Organization Connection: durable App Manifest flow, verification, runtime tokens, and routes."""

from __future__ import annotations

from datetime import timedelta
import json
import threading

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore, get_default_store, set_default_store
from sandbox.factory_db import FactoryDatabase
from sandbox.github_app import _client, _connection_store, _flows, _launch, _runtime, _routes
from sandbox.github_app._client import (
    GitHubAppCredentials,
    GitHubAppError,
    InstallationToken,
    ManifestApp,
    RUNTIME_PERMISSIONS,
    list_installation_repositories,
    mint_runtime_token,
    validate_installation_details,
    verify_app_identity,
    exchange_manifest_code,
)
from sandbox.github_app._connection_store import GitHubConnectionStore, now_utc
from sandbox.github_app._store import GitHubLaunchStore
from sandbox.host_config import HostConfig, _state

pytestmark = pytest.mark.slow_sandbox

DETAILS = {
    "app_slug": "sf-factory-app",
    "installation_account": "acme",
    "account_type": "Organization",
    "repository_selection": "selected",
    "suspended_at": None,
    "permissions": {
        "metadata": "read",
        "contents": "write",
        "actions": "write",
        "workflows": "write",
        "issues": "write",
        "pull_requests": "write",
    },
}


class FakeClient:
    def __init__(self, *responses: httpx.Response):
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict]] = []

    def _call(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    def get(self, url: str, **kwargs):
        return self._call("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self._call("POST", url, **kwargs)

    def delete(self, url: str, **kwargs):
        return self._call("DELETE", url, **kwargs)


@pytest.fixture
def connected_store(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    _runtime.invalidate_runtime_token()
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: dict(DETAILS))
    monkeypatch.setattr(_flows, "_count_repositories", lambda app: 3)
    yield store
    _runtime.invalidate_runtime_token()
    set_default_store(None)


def _legacy_entries(config: HostConfig) -> None:
    def add_test(record):
        from sandbox.host_config._state import Entry

        record.entries["gh_token"] = Entry(value="ghp_legacy_pat_should_be_removed")
        record.entries["gh_org_name"] = Entry(value="legacy-org")
        record.seeded.extend(["gh_token", "gh_org_name"])

    _state.modify(config.store, _state.CREDENTIALS_RECORD, add_test)
    _state.modify(config.store, _state.SETTINGS_RECORD, add_test)


def _stored_names(store, record_name: str) -> set[str]:
    names: set[str] = set()

    def read(record):
        names.update(record.entries)
        return None

    _state.modify(store, record_name, read)
    return names


def test_manifest_flow_creates_install_flow_verifies_and_saves_without_returning_secrets(monkeypatch, connected_store):
    config = HostConfig()
    _legacy_entries(config)
    store = _connection_store.default_connection_store()
    monkeypatch.setattr(_flows, "exchange_manifest_code", lambda code: ManifestApp("4242", "sf-factory-app", "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----", "client"))
    monkeypatch.setattr(_flows, "verify_app_identity", lambda app_id, key: {"app_slug": "sf-factory-app"})

    started = _runtime.start_manifest_flow(
        account_type="organization", organization="acme", origin="https://factory.example.com",
        return_url="https://factory.example.com/settings?section=connections",
        store=store,
    )
    manifest = started["manifest"]
    assert manifest["redirect_url"] == "https://factory.example.com/api/github-app/connection/callback"
    assert manifest["default_permissions"] == RUNTIME_PERMISSIONS
    assert set(manifest["default_permissions"]) == {
        "metadata", "contents", "actions", "workflows", "issues", "pull_requests",
    }
    assert all(value == "read" for key, value in manifest["default_permissions"].items() if key == "metadata")
    assert all(value == "write" for key, value in manifest["default_permissions"].items() if key != "metadata")
    assert started["manifest_url"] == "https://github.com/organizations/acme/settings/apps/new"
    assert store.pending_flow().return_url == "https://factory.example.com/settings?section=connections"
    pending = _runtime.connection_status(store)
    assert pending["state"] == "pending_manifest"
    assert "PRIVATE KEY" not in json.dumps(pending) and started["flow_state"] not in json.dumps(pending)

    converted = _runtime.complete_manifest_callback(code="temp-code", state=started["flow_state"], store=store)
    assert converted["redirect_url"].startswith("https://github.com/apps/sf-factory-app/installations/new?state=")
    with pytest.raises(GitHubAppError, match="expired or was already used"):
        _runtime.complete_manifest_callback(code="temp-code", state=started["flow_state"], store=store)

    install_flow = store.pending_flow()
    assert install_flow is not None and install_flow.phase == "install"
    installed = _runtime.complete_install_callback(
        installation_id="98765", state=install_flow.state, setup_action="install", store=store
    )
    assert installed["connection"]["organization"] == "acme" and installed["connection"]["state"] == "connected"
    assert config.resolve("github_app_id") == "4242"
    assert config.resolve("github_app_installation_id") == "98765"
    assert config.resolve("github_app_private_key").startswith("-----BEGIN PRIVATE KEY-----")
    assert "gh_token" not in _stored_names(connected_store, _state.CREDENTIALS_RECORD)
    assert "gh_org_name" not in _stored_names(connected_store, _state.SETTINGS_RECORD)
    status = _runtime.connection_status(store)
    assert status["configured"] is True and status["connection"]["repositories_count"] == 3
    assert status["connection"]["repository_selection"] == "selected"
    dumped = json.dumps(status)
    assert "PRIVATE KEY" not in dumped and "key\n" not in dumped and "ghp_legacy" not in dumped


def test_installation_callback_refuses_wrong_organization_and_preserves_existing_connection(connected_store, monkeypatch):
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: dict(DETAILS, installation_account="other-org"))
    monkeypatch.setattr(_flows, "exchange_manifest_code", lambda code: ManifestApp("4242", "sf-factory-app", "key", "client"))
    monkeypatch.setattr(_flows, "verify_app_identity", lambda app_id, key: {"app_slug": "sf-factory-app"})
    store = _connection_store.default_connection_store()
    # Establish an existing connection first.
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: dict(DETAILS))
    _runtime.save_app_credentials(app_id="111", installation_id="222", private_key="-----BEGIN PRIVATE KEY-----\nold\n-----END PRIVATE KEY-----", store=store)
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: dict(DETAILS, installation_account="other-org"))
    started = _runtime.start_manifest_flow(account_type="organization", organization="acme", origin="https://f.example.com", store=store)
    _runtime.complete_manifest_callback(code="code", state=started["flow_state"], store=store)
    install_flow = store.pending_flow()
    with pytest.raises(GitHubAppError, match="not the chosen organization"):
        _runtime.complete_install_callback(installation_id="999", state=install_flow.state, store=store)
    assert store.connection().organization == "acme"
    assert HostConfig().resolve("github_app_id") == "111"


def test_installation_details_refuse_suspended_and_under_permissioned_apps():
    validate_installation_details(dict(DETAILS))
    with pytest.raises(GitHubAppError, match="suspended"):
        validate_installation_details(dict(DETAILS, suspended_at="2026-12-16T00:00:00Z"))
    with pytest.raises(GitHubAppError, match="missing required permissions"):
        validate_installation_details(dict(DETAILS, permissions=dict(DETAILS["permissions"], contents="read", issues="read")))
    with pytest.raises(GitHubAppError, match=r"Actions \(write\)"):
        validate_installation_details(dict(DETAILS, permissions=dict(DETAILS["permissions"], actions="read")))
    with pytest.raises(GitHubAppError, match="missing required permissions"):
        validate_installation_details(dict(DETAILS, permissions={"metadata": "read"}))
    with pytest.raises(GitHubAppError, match="repository selection"):
        validate_installation_details(dict(DETAILS, repository_selection=""))


def test_stale_permissions_block_launches_until_verified_and_then_exchange_works(connected_store, monkeypatch):
    store = _connection_store.default_connection_store()
    _runtime.save_app_credentials(
        app_id="10", installation_id="20",
        private_key="-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----",
        store=store,
    )
    stale = {key: value for key, value in DETAILS["permissions"].items() if key != "actions"}
    store.save_connection(
        organization="acme", app_id="10", app_slug="sf-factory-app",
        installation_id="20", repository_selection="selected",
        permissions=stale, repositories_count=3,
    )
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    status = _runtime.connection_status(store)
    assert status["configured"] is False and status["state"] == "error"
    assert "Actions (write)" in (status["error"] or "")
    assert _runtime.connection_ready() is False

    launch_store = GitHubLaunchStore(connected_store.database)
    with pytest.raises(GitHubAppError, match=r"Actions \(write\)"):
        _launch.issue_for_launch("example-org/app", "sandbox", origin="https://f.example", store=launch_store)
    assert launch_store.for_sandbox("sandbox") == []

    app = FastAPI()
    app.include_router(_routes.management_router)
    route = TestClient(app).post(
        "/api/github-app/launch-credentials",
        json={"repository": "example-org/app", "sandbox_id": "route-sandbox"},
    )
    assert route.status_code == 409 and "Actions (write)" in route.json()["detail"]
    assert launch_store.for_sandbox("route-sandbox") == []

    verified = _runtime.verify_connection(store)
    assert verified["configured"] is True and verified["connection"]["permissions"]["actions"] == "write"
    assert _runtime.connection_ready() is True
    env = _launch.issue_for_launch("example-org/app", "sandbox", origin="https://f.example", store=launch_store)
    minted = InstallationToken("ghs_upgraded", "2099-01-01T00:00:00Z")
    monkeypatch.setattr(_launch, "mint_repository_token", lambda repository: minted)
    assert _launch.exchange(env["FACTORY_GITHUB_CAPABILITY"], store=launch_store) == (
        "ghs_upgraded", "2099-01-01T00:00:00Z",
    )


def test_runtime_token_is_a_cached_installation_token_and_never_falls_back_to_a_pat(connected_store, monkeypatch):
    store = _connection_store.default_connection_store()
    _runtime.save_app_credentials(app_id="10", installation_id="20", private_key="-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----", store=store)
    monkeypatch.setenv("GH_TOKEN", "ghp_operator_pat_must_not_be_used")
    monkeypatch.setenv("GH_ORG_NAME", "stale")
    calls = []

    def mint(app):
        calls.append(app)
        return InstallationToken("ghs_runtime", "2099-01-01T00:00:00Z")

    monkeypatch.setattr(_runtime, "mint_runtime_token", mint)
    assert _runtime.runtime_token_or_none() == "ghs_runtime"
    assert _runtime.runtime_token_or_none() == "ghs_runtime"
    assert len(calls) == 1
    assert _runtime.connected_organization() == "acme"
    token = _runtime.runtime_installation_token()
    assert token is not None and token.expires_at == "2099-01-01T00:00:00Z"

    # A suspended/under-permissioned mint marks the connection error and never uses the environment PAT.
    def reject(app):
        raise GitHubAppError("The GitHub App installation lacks required permissions.", status=422)

    _runtime.invalidate_runtime_token()
    monkeypatch.setattr(_runtime, "mint_runtime_token", reject)
    with pytest.raises(GitHubAppError, match="lacks required permissions"):
        _runtime.runtime_token_or_none()
    assert store.connection().status == "error"
    assert "lacks required permissions" in (store.connection().error or "")

    # Removing the connection leaves no token and no environment fallback.
    _runtime.remove_connection(store)
    assert store.connection() is None
    assert _runtime.runtime_token_or_none() is None


def test_verify_connection_marks_error_and_remove_clears_credentials(connected_store, monkeypatch):
    store = _connection_store.default_connection_store()
    _runtime.save_app_credentials(app_id="10", installation_id="20", private_key="-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----", store=store)
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: (_ for _ in ()).throw(GitHubAppError("GitHub did not find that App installation.", status=404)))
    with pytest.raises(GitHubAppError, match="did not find"):
        _runtime.verify_connection(store)
    assert store.connection().status == "error"
    monkeypatch.setattr(_flows, "verify_credentials", lambda app: dict(DETAILS))
    status = _runtime.verify_connection(store)
    assert status["configured"] is True and status["connection"]["state"] == "connected"
    removed = _runtime.remove_connection(store)
    assert removed["removed"] is True
    assert HostConfig().resolve("github_app_id") is None
    assert HostConfig().resolve("github_app_installation_id") is None
    assert HostConfig().resolve("github_app_private_key") is None
    assert store.connection() is None


def test_app_manifest_client_exchange_and_identity_checks(monkeypatch):
    monkeypatch.setattr(_client, "app_jwt", lambda app, now=None: "eyJ.temp.token")
    client = FakeClient(httpx.Response(201, json={
        "id": 555, "slug": "my-app", "pem": "PEM", "client_id": "cid",
    }))
    app = exchange_manifest_code("temp-code", http_client=client)
    assert app.app_id == "555" and app.slug == "my-app" and app.private_key == "PEM"
    assert "app-manifests/temp-code/conversions" in client.calls[0][1]
    client = FakeClient(httpx.Response(200, json={"slug": "my-app"}))
    assert verify_app_identity("555", "key", http_client=client) == {"app_slug": "my-app"}
    client = FakeClient(httpx.Response(422))
    with pytest.raises(GitHubAppError, match="refused|rejected|missing|permissions"):
        mint_runtime_token(GitHubAppCredentials("1", "2", "key"), http_client=client)
    requested = client.calls[0][2]["json"]
    assert requested == {"permissions": RUNTIME_PERMISSIONS}
    assert "repositories" not in requested
    client = FakeClient(httpx.Response(200, json={"total_count": 1, "repositories": [{"full_name": "acme/app"}]}))
    total, repos = list_installation_repositories("ghs_token", http_client=client)
    assert total == 1 and repos[0]["full_name"] == "acme/app"


def test_connection_store_flows_are_one_time_and_expire(tmp_path):
    store = GitHubConnectionStore(FactoryDatabase(tmp_path / "factory.db"))
    flow = store.create_manifest_flow("organization", "acme", "https://f.example/settings")
    assert store.pending_flow(now=now_utc()).phase == "manifest"
    results = []
    barrier = threading.Barrier(2)

    def consume():
        barrier.wait()
        results.append(store.consume_flow(flow.state, "manifest"))

    threads = [threading.Thread(target=consume) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(item is not None for item in results) == 1
    expired = store.create_manifest_flow("organization", "acme", None)
    assert store.consume_flow(expired.state, "manifest", now=now_utc() + timedelta(minutes=20)) is None
    assert store.pending_flow(now=now_utc() + timedelta(minutes=20)) is None
    install = store.create_install_flow(
        account_type="organization", organization="acme", return_url="https://f/x",
        app_id="1", app_slug="slug", app_private_key="PEM",
    )
    assert store.consume_flow(install.state, "install") is not None
    assert store.consume_flow(install.state, "install") is None
    record = store.save_connection(
        organization="acme", app_id="1", app_slug="slug", installation_id="2",
        repository_selection="all", permissions={"contents": "write"}, repositories_count=4,
    )
    assert record.status == "connected" and store.connection().public()["repositories_count"] == 4
    assert "PEM" not in json.dumps(record.public())


def test_http_routes_manifest_callback_status_verify_and_remove(connected_store, monkeypatch):
    app = FastAPI()
    app.include_router(_routes.management_router)
    client = TestClient(app)
    monkeypatch.setattr(_flows, "exchange_manifest_code", lambda code: ManifestApp("555", "my-app", "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----", "cid"))
    monkeypatch.setattr(_flows, "verify_app_identity", lambda app_id, key: {"app_slug": "my-app"})

    started = client.post("/api/github-app/connection/manifest", json={"account_type": "organization", "organization": "acme"}, headers={"origin": "https://factory.example.com"})
    assert started.status_code == 200
    body = started.json()
    assert body["manifest_url"] == "https://github.com/organizations/acme/settings/apps/new"
    assert "state" not in body["manifest"]

    first = client.get("/api/github-app/connection/callback", params={"code": "one", "state": body["flow_state"]}, follow_redirects=False)
    assert first.status_code == 303
    assert first.headers["location"].startswith("https://github.com/apps/my-app/installations/new?state=")
    install_flow = _connection_store.default_connection_store().pending_flow()

    second = client.get("/api/github-app/connection/callback", params={"installation_id": "1234", "state": install_flow.state, "setup_action": "install"}, follow_redirects=False)
    assert second.status_code == 303
    assert "github_app=connected" in second.headers["location"]
    assert "section=connections" in second.headers["location"]
    status = client.get("/api/github-app")
    assert status.status_code == 200
    assert status.json()["state"] == "connected"
    assert status.json()["connection"]["organization"] == "acme"
    assert "PRIVATE KEY" not in status.text

    verified = client.post("/api/github-app/connection/verify")
    assert verified.status_code == 200
    assert verified.json()["configured"] is True
    removed = client.delete("/api/github-app/connection")
    assert removed.status_code == 200 and removed.json()["removed"] is True
    assert client.get("/api/github-app").json()["state"] == "not_connected"

    # Callback errors redirect to the stored dashboard return URL instead of leaking details.
    upstream = client.post("/api/github-app/connection/manifest", json={"account_type": "organization", "organization": "acme"}, headers={"origin": "https://factory.example.com"})
    bad = client.get("/api/github-app/connection/callback", params={"code": "one", "state": "missing-state"}, follow_redirects=False)
    assert bad.status_code == 400
    assert upstream.status_code == 200


def test_manual_import_and_verify_skill_route_compatibility(connected_store):
    app = FastAPI()
    app.include_router(_routes.management_router)
    client = TestClient(app)
    response = client.put("/api/github-app", json={
        "app_id": "555", "installation_id": "777",
        "private_key": "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----",
    })
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert "PRIVATE KEY" not in response.text
    assert client.post("/api/github-app/verify").status_code == 200
    assert client.delete("/api/github-app").json()["removed"] is True
