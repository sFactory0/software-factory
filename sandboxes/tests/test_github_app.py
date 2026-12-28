"""GitHub App access is one repository, read-write, and dies with its launch (ADR 0202)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.factory_db import FactoryDatabase
from sandbox.github_app import _client, _launch, _routes
from sandbox.github_app._client import (
    GitHubAppCredentials,
    GitHubAppError,
    InstallationToken,
    REQUIRED_PERMISSION_LEVELS,
    RUNTIME_PERMISSIONS,
    SANDBOX_PERMISSIONS,
)
from sandbox.github_app._connection_store import GitHubConnectionStore
from sandbox.github_app._store import GitHubLaunchStore, iso, utc_now
from sandbox.host_config._errors import Rejected, Unavailable

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture(scope="module")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


@pytest.fixture
def app(private_key) -> GitHubAppCredentials:
    return GitHubAppCredentials("12345", "67890", private_key)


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


def test_the_app_jwt_names_the_app_and_lives_for_less_than_ten_minutes(app):
    token = _client.app_jwt(app, now=1_800_000_000)
    claims = jwt.decode(token, options={"verify_signature": False})
    assert claims["iss"] == "12345"
    assert claims["iat"] < 1_800_000_000
    assert 0 < claims["exp"] - 1_800_000_000 <= 600


def test_minting_names_one_repository_with_write_permissions(app):
    client = FakeClient(
        httpx.Response(201, json={"token": "ghs_installation", "expires_at": "2026-12-13T07:00:00Z"})
    )
    token = _client.mint_repository_token("example-org/private-app", app=app, http_client=client)

    assert token.token == "ghs_installation"
    method, url, kwargs = client.calls[0]
    assert method == "POST"
    assert url.endswith("/app/installations/67890/access_tokens")
    requested = kwargs["json"]
    assert requested == {
        "repositories": ["private-app"],
        "permissions": {
            "contents": "write",
            "actions": "write",
            "workflows": "write",
            "issues": "write",
            "pull_requests": "write",
            "metadata": "read",
        },
    }
    # One installation token reaches one repository: no owner, no second name, no repository list.
    assert "owner" not in requested
    assert len(requested["repositories"]) == 1
    assert kwargs["headers"]["Authorization"].startswith("Bearer ey")


def test_sandbox_tokens_write_code_workflows_issues_and_pulls_but_never_admin():
    # ADR 0202 (amended 2026-12-19): the sandbox token may change its one repository's code, workflow files,
    # dispatch its workflows manually, and manage issues and pull requests. Administration and every other App
    # permission stay out of its reach.
    assert _client.SANDBOX_PERMISSIONS == {
        "contents": "write",
        "actions": "write",
        "workflows": "write",
        "issues": "write",
        "pull_requests": "write",
        "metadata": "read",
    }


def test_a_write_token_request_refuses_more_than_one_repository(app):
    for repository in ("", "example-org", "example-org/", "/private-app", "example-org/private-app/extra"):
        with pytest.raises(GitHubAppError, match="owner/repository"):
            _client.mint_repository_token(repository, app=app, http_client=FakeClient())


def test_a_rejected_installation_is_a_safe_operator_message(app):
    client = FakeClient(httpx.Response(404, json={"message": "Not Found"}))
    with pytest.raises(GitHubAppError, match="did not find") as caught:
        _client.mint_repository_token("example-org/private-app", app=app, http_client=client)
    assert caught.value.status == 404


def test_revocation_accepts_an_already_invalid_token():
    client = FakeClient(httpx.Response(401))
    _client.revoke_token("ghs_expired", http_client=client)
    assert client.calls[0][0] == "DELETE"
    assert client.calls[0][1] == "https://api.github.com/installation/token"


def test_verification_reads_the_app_and_installation_without_returning_secrets(app):
    client = FakeClient(
        httpx.Response(200, json={"slug": "factory-sandboxes"}),
        httpx.Response(200, json={"account": {"login": "example-org"}, "repository_selection": "selected"}),
    )
    details = _client.verify_credentials(app, http_client=client)
    assert details["app_slug"] == "factory-sandboxes"
    assert details["installation_account"] == "example-org"
    assert details["repository_selection"] == "selected"
    assert details["suspended_at"] is None
    assert "private_key" not in str(details)


def test_launch_capabilities_record_the_issuing_backend(tmp_path):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    for backend in ("modal", "docker", "openshell"):
        store.issue("example-org/app", f"{backend}-sandbox", backend=backend)
    by_sandbox = {row["sandbox_id"]: row["backend"] for row in store.list()}
    assert by_sandbox == {
        "modal-sandbox": "modal",
        "docker-sandbox": "docker",
        "openshell-sandbox": "openshell",
    }


def test_launch_capabilities_are_hashed_at_rest_and_expire(tmp_path):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    credential_id, secret = store.issue("example-org/app", "openshell-device-box", now=utc_now())
    assert store.authorize(credential_id, secret) is not None
    assert store.authorize(credential_id, "wrong") is None
    assert store.authorize(credential_id, secret, now=utc_now() + timedelta(days=8)) is None

    store.revoke(credential_id)
    assert store.authorize(credential_id, secret) is None
    assert "secret" not in str(store.list())


def test_the_endpoint_carries_no_secret_of_its_own():
    assert _launch.token_endpoint("https://factory.example.com") == (
        "https://factory.example.com/api/device-access/github-token"
    )


def test_issue_for_launch_returns_the_capability_only_when_the_app_is_configured(
    monkeypatch, tmp_path, app
):
    state = FactoryStateStore(tmp_path)
    set_default_store(state)
    try:
        store = GitHubLaunchStore(state.database)
        monkeypatch.setattr(_launch, "credentials", lambda: None)
        assert _launch.issue_for_launch("example-org/app", "sandbox", origin="https://f.example", store=store) == {}

        GitHubConnectionStore(state.database).save_connection(
            organization="example-org", app_id=app.app_id, app_slug="app",
            installation_id=app.installation_id, repository_selection="selected",
            permissions=dict(RUNTIME_PERMISSIONS), repositories_count=1,
        )
        monkeypatch.setattr(_launch, "credentials", lambda: app)
        monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
        env = _launch.issue_for_launch("example-org/app", "sandbox", origin="https://f.example", store=store)
        assert env["FACTORY_GITHUB_TOKEN_URL"] == "https://f.example/api/device-access/github-token"
        assert env["FACTORY_GITHUB_CAPABILITY"].count(".") == 1
        assert store.for_sandbox("sandbox")[0].repository == "example-org/app"
    finally:
        set_default_store(None)


def test_revoke_launch_revokes_every_recorded_token(monkeypatch, tmp_path, app):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    monkeypatch.setattr(_launch, "credentials", lambda: app)
    revoked: list[str] = []
    monkeypatch.setattr(_launch, "revoke_token", lambda token: revoked.append(token))

    result = _launch.revoke_launch("sandbox", store=store)

    assert result["revoked"] == 1 and result["pending"] == 0
    assert revoked == ["ghs_one"]
    assert store.authorize(credential_id, "") is None


def test_a_write_capability_mints_and_revokes_only_its_one_repository(monkeypatch, tmp_path):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    credential_id, secret = store.issue("example-org/private-app", "sandbox")
    minted: list[str] = []
    expiry = iso(utc_now() + timedelta(hours=1))

    def mint(repository, **_kwargs):
        minted.append(repository)
        return InstallationToken("ghs_write", expiry)

    monkeypatch.setattr(_launch, "mint_repository_token", mint)
    token, expires_at = _launch.exchange(f"{credential_id}.{secret}", store=store)

    assert (token, expires_at) == ("ghs_write", expiry)
    assert minted == ["example-org/private-app"]
    assert store.outstanding_tokens(credential_id) == ["ghs_write"]

    revoked: list[str] = []
    monkeypatch.setattr(_launch, "revoke_token", lambda value: revoked.append(value))
    result = _launch.revoke_launch("sandbox", store=store)

    assert revoked == ["ghs_write"]
    assert result == {"credentials": 1, "revoked": 1, "pending": 0, "error": None}
    assert store.authorize(credential_id, secret) is None


def test_revocation_attempts_every_token_after_one_failure(monkeypatch, tmp_path):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    store.record_token(credential_id, "ghs_two", iso(utc_now() + timedelta(hours=1)))
    attempts: list[str] = []

    def flaky(token):
        attempts.append(token)
        if token == "ghs_one":
            raise GitHubAppError("offline")

    monkeypatch.setattr(_launch, "revoke_token", flaky)
    first = _launch.revoke_launch("sandbox", store=store)

    assert attempts == ["ghs_one", "ghs_two"]
    assert first["pending"] == 1 and first["revoked"] == 0
    assert store.outstanding_tokens(credential_id) == ["ghs_one"]

    monkeypatch.setattr(_launch, "revoke_token", lambda token: attempts.append(token))
    second = _launch.revoke_launch("sandbox", store=store)

    assert second["pending"] == 0 and second["revoked"] == 1
    assert store.outstanding_tokens(credential_id) == []


def test_a_failed_revocation_is_visible_and_marked_pending(monkeypatch, tmp_path, app):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    credential_id, _ = store.issue("example-org/app", "sandbox")
    store.record_token(credential_id, "ghs_one", iso(utc_now() + timedelta(hours=1)))
    monkeypatch.setattr(_launch, "revoke_token", lambda token: (_ for _ in ()).throw(GitHubAppError("offline")))

    result = _launch.revoke_launch("sandbox", store=store)

    assert result["pending"] == 1
    assert "still valid" in str(result["error"])
    assert store.pending_cleanup()[0]["sandbox_id"] == "sandbox"


def _device_app() -> TestClient:
    app = FastAPI()
    app.include_router(_routes.device_router)
    return TestClient(app)


def test_the_token_route_refuses_bad_capabilities_without_leaking_details(monkeypatch):
    client = _device_app()
    def refuse(credential):
        raise _launch.CapabilityError("The GitHub access capability is invalid or expired.", status=401)

    monkeypatch.setattr(_routes, "exchange", refuse)
    response = client.post("/api/device-access/github-token", json={"credential": "a.b"})
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert "token" not in response.text.casefold()


@pytest.mark.parametrize(("status", "expected"), [(422, 409), (403, 503), (None, 503)])
def test_the_token_route_maps_connection_failures_without_401(monkeypatch, status, expected):
    client = _device_app()
    message = "The GitHub App installation is missing required permissions: Actions (write)."
    monkeypatch.setattr(
        _routes, "exchange",
        lambda credential: (_ for _ in ()).throw(GitHubAppError(message, status=status)),
    )
    response = client.post("/api/device-access/github-token", json={"credential": "a.b"})
    assert response.status_code == expected
    assert response.json() == {"detail": message}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("credential", ["", "a", "a.", ".b", "missing.secret"])
def test_exchange_rejects_invalid_capabilities_with_a_401(tmp_path, credential):
    store = GitHubLaunchStore(FactoryDatabase(tmp_path / "factory.db"))
    with pytest.raises(_launch.CapabilityError) as caught:
        _launch.exchange(credential, store=store)
    assert caught.value.status == 401


def test_runtime_sandbox_and_required_permission_sets_agree():
    assert set(RUNTIME_PERMISSIONS) == set(SANDBOX_PERMISSIONS)
    for name, level in REQUIRED_PERMISSION_LEVELS.items():
        assert RUNTIME_PERMISSIONS[name] == level
        assert SANDBOX_PERMISSIONS[name] == level
    assert RUNTIME_PERMISSIONS["metadata"] == SANDBOX_PERMISSIONS["metadata"] == "read"


def test_the_token_route_returns_the_short_lived_token(monkeypatch):
    client = _device_app()
    monkeypatch.setattr(_routes, "exchange", lambda credential: ("ghs_token", "2026-12-13T07:00:00Z"))
    response = client.post("/api/device-access/github-token", json={"credential": "a.b"})
    assert response.status_code == 200
    assert response.json()["token"] == "ghs_token"
    assert response.headers["cache-control"] == "no-store"


def test_the_settings_view_reports_state_without_returning_the_private_key(monkeypatch, tmp_path):
    from sandbox.apps._store import FactoryStateStore, set_default_store
    from sandbox.github_app._connection_store import GitHubConnectionStore
    from sandbox.host_config import HostConfig

    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    try:
        config = HostConfig()
        config.save("github_app_id", "12345")
        config.save("github_app_installation_id", "67890")
        config.save("github_app_private_key", "-----BEGIN PRIVATE KEY-----\nfake\n-----END PRIVATE KEY-----", verify=False)
        GitHubConnectionStore(store.database).save_connection(
            organization="acme", app_id="12345", app_slug="factory-sandboxes",
            installation_id="67890", repository_selection="selected",
            permissions=dict(RUNTIME_PERMISSIONS), repositories_count=2,
        )
        GitHubLaunchStore(store.database).issue("example-org/app", "sandbox")
        app = FastAPI()
        app.include_router(_routes.management_router)
        response = TestClient(app).get("/api/github-app")
        body = response.json()
        assert response.status_code == 200
        assert body["configured"] is True
        assert body["connection"]["organization"] == "acme"
        assert "value" not in body["private_key"]
        assert "PRIVATE KEY" not in response.text
        assert body["pending_cleanup"] == []
        assert response.headers["cache-control"] == "no-store"
    finally:
        set_default_store(None)


def test_the_verify_hook_maps_a_rejection_to_rejected_and_a_network_fault_to_unavailable(monkeypatch):
    from sandbox.host_config import _github_app_verify as hook
    from sandbox.host_config import _service

    monkeypatch.setattr(_service.HostConfig, "resolve", lambda self, name: {"github_app_id": "1", "github_app_installation_id": "2"}.get(name))
    monkeypatch.setattr(
        "sandbox.github_app._client.verify_credentials",
        lambda app: (_ for _ in ()).throw(GitHubAppError("rejected", status=401)),
    )
    with pytest.raises(Rejected):
        hook.verify_github_app_private_key("key")

    monkeypatch.setattr(
        "sandbox.github_app._client.verify_credentials",
        lambda app: (_ for _ in ()).throw(GitHubAppError("offline")),
    )
    with pytest.raises(Unavailable):
        hook.verify_github_app_private_key("key")
