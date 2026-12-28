"""Vercel connection: device sign-in, token refresh, and the connection routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.vercel import VercelService, VercelStore, create_router
from sandbox.vercel._device import CLI_CLIENT_ID, DISCOVERY_URL
from sandbox.vercel._service import VercelError

pytestmark = pytest.mark.slow_sandbox

TEAM = {"id": "team_1", "slug": "acme", "name": "Acme"}


class FakeTransport:
    """One fake for Vercel's OAuth and REST hosts; every call is recorded."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[str, str, dict | None, dict | None, dict | None]] = []

    def __call__(self, method, url, *, form=None, json=None, headers=None):
        self.calls.append((method, url, form, json, headers))
        return self.handler(method, url, form, json, headers)


def service(tmp_path: Path, transport, clock=lambda: 1000.0):
    store = VercelStore(str(tmp_path / "factory.db"))
    return VercelService(store, transport=transport, clock=clock), store


def connected(store: VercelStore, *, expires_at=10_000.0, access="access-1", refresh="refresh-1"):
    store.save_connection(
        account_id="user_1", account_name="Operator", account_email="op@example.test",
        teams=[TEAM], team=TEAM, access_token=access, refresh_token=refresh, expires_at=expires_at,
    )


DISCOVERY = {
    "issuer": "https://vercel.com",
    "device_authorization_endpoint": "https://api.vercel.com/login/oauth/device-authorization",
    "token_endpoint": "https://api.vercel.com/login/oauth/token",
    "revocation_endpoint": "https://api.vercel.com/login/oauth/token/revoke",
}


def device_transport(polls: list[str]):
    def handler(method, url, form, body, headers):
        url = url.split("?")[0]
        if url == DISCOVERY_URL:
            return 200, DISCOVERY
        if url.endswith("/device-authorization"):
            assert form["client_id"] == CLI_CLIENT_ID
            return 200, {
                "device_code": "device-secret", "user_code": "ABCD-1234",
                "verification_uri": "https://vercel.com/device", "verification_uri_complete": "https://vercel.com/device?code=ABCD-1234",
                "expires_in": 900, "interval": 5,
            }
        if url.endswith("/login/oauth/token") and form and form.get("grant_type", "").startswith("urn:ietf"):
            answer = polls.pop(0)
            if answer == "pending":
                return 400, {"error": "authorization_pending"}
            return 200, {"access_token": "access-new", "refresh_token": "refresh-new", "expires_in": 3600, "token_type": "Bearer"}
        if url.endswith("/v2/user"):
            return 200, {"user": {"id": "user_1", "name": "Operator", "email": "op@example.test", "defaultTeamId": "team_1"}}
        if url.endswith("/v2/teams"):
            return 200, {"teams": [TEAM]}
        raise AssertionError(f"unexpected {method} {url}")
    return FakeTransport(handler)


def test_device_sign_in_polls_at_the_interval_and_never_returns_the_device_code(tmp_path):
    clocks = [1000.0]
    transport = device_transport(["pending", "ready"])
    vercel, store = service(tmp_path, transport, clock=lambda: clocks[0])

    started = vercel.sign_in_start()
    assert started["connected"] is False
    assert started["attempt"]["user_code"] == "ABCD-1234"
    assert "device-secret" not in json.dumps(started)

    clocks[0] += 2
    vercel.sign_in_poll()
    assert len([call for call in transport.calls if call[1].endswith("/token")]) == 0

    clocks[0] += 4
    pending = vercel.sign_in_poll()
    assert pending["connected"] is False and pending["attempt"]["status"] == "pending"

    clocks[0] += 6
    ready = vercel.sign_in_poll()
    assert ready["connected"] is True
    assert ready["account"]["email"] == "op@example.test"
    assert ready["team"] == {"id": "team_1", "slug": "acme", "name": "Acme"}
    assert ready["attempt"] is None
    assert store.connection()["access_token"] == "access-new"
    assert "access-new" not in json.dumps(ready)


def test_two_store_instances_share_one_coordinated_refresh(tmp_path):
    import threading

    from sandbox.vercel._credentials import VercelCredentials

    joined = threading.Event()
    release = threading.Event()
    token_calls = []

    def handler(method, url, form, body, headers):
        cleaned = url.split("?")[0]
        if cleaned == DISCOVERY_URL:
            return 200, DISCOVERY
        if cleaned.endswith("/login/oauth/token"):
            token_calls.append(form)
            joined.set()
            release.wait(timeout=5)
            return 200, {"access_token": "access-shared", "refresh_token": "refresh-shared", "expires_in": 3600}
        raise AssertionError(f"unexpected {method} {url}")

    path = str(tmp_path / "factory.db")
    first_store = VercelStore(path)
    second_store = VercelStore(path)
    connected(first_store, expires_at=1000.0)
    transport = FakeTransport(handler)
    first = VercelCredentials(first_store, transport=transport, clock=lambda: 2000.0, wait_interval=0.01)
    second = VercelCredentials(second_store, transport=transport, clock=lambda: 2000.0, wait_interval=0.01)
    result = {}

    def run_first():
        result["first"] = first.access_token()

    thread = threading.Thread(target=run_first)
    thread.start()
    assert joined.wait(timeout=5)
    started = threading.Thread(target=lambda: result.setdefault("second", second.access_token()))
    started.start()
    release.set()
    thread.join(timeout=5)
    started.join(timeout=5)

    assert result == {"first": "access-shared", "second": "access-shared"}
    assert len(token_calls) == 1
    assert VercelStore(path).connection()["refresh_token"] == "refresh-shared"


def test_connection_reads_a_legacy_iso_updated_timestamp(tmp_path):
    import sqlite3

    path = tmp_path / "factory.db"
    store = VercelStore(str(path))
    connected(store)
    with sqlite3.connect(path) as database:
        database.execute(
            "UPDATE vercel_connection SET updated = ? WHERE id = 1",
            ("2026-12-13T16:20:28.479413+00:00",),
        )
    row = store.connection()
    assert row is not None
    assert isinstance(row["updated"], float) and row["updated"] > 0


def test_the_sign_in_routes_map_failures_and_keep_tokens_private(tmp_path):
    store = VercelStore(str(tmp_path / "factory.db"))
    clocks = [1000.0]
    app = FastAPI()
    app.include_router(create_router(
        store, transport=device_transport(["ready"]), clock=lambda: clocks[0],
    ))
    client = TestClient(app)
    started = client.post("/api/vercel/sign-in")
    assert started.status_code == 200
    assert "device-secret" not in started.text
    clocks[0] += 6
    client.get("/api/vercel/sign-in")
    view = client.get("/api/vercel/connection").json()
    assert view["connected"] is True
    assert "access-new" not in json.dumps(view)


def test_the_retired_per_app_hosting_routes_are_gone(tmp_path):
    store = VercelStore(str(tmp_path / "factory.db"))
    app = FastAPI()
    app.include_router(create_router(store))
    client = TestClient(app)
    for method, path in (
        ("GET", "/api/projects/my-app/vercel"),
        ("PUT", "/api/projects/my-app/vercel"),
        ("DELETE", "/api/projects/my-app/vercel"),
        ("POST", "/api/projects/my-app/vercel/prepare"),
        ("GET", "/api/projects/my-app/vercel/commits"),
        ("POST", "/api/projects/my-app/vercel/deploy"),
        ("POST", "/api/projects/my-app/vercel/refresh"),
        ("POST", "/api/projects/my-app/vercel/cancel"),
        ("GET", "/api/vercel/projects"),
    ):
        assert client.request(method, path, json={}).status_code == 404, (method, path)


def test_an_api_401_is_reported_as_an_expired_connection(tmp_path):
    transport = FakeTransport(lambda method, url, form, body, headers: (401, {"error": {"message": "bad token"}}))
    vercel, store = service(tmp_path, transport)
    connected(store)
    with pytest.raises(VercelError) as error:
        vercel.refresh_account()
    assert error.value.status == 401
    assert "expired" in str(error.value).lower()
