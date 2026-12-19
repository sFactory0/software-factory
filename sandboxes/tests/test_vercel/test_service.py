"""Vercel Hosting: device sign-in, token refresh, repository preparation, and on-request deploys."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from projects_support import MemoryConfigStore

from sandbox.vercel import VercelHostingStore, VercelService, VercelStore, create_router
from sandbox.vercel._device import CLI_CLIENT_ID, DISCOVERY_URL
from sandbox.vercel._service import VercelError
from sandbox.config_store import ConfigStoreHTTPError


class Records(MemoryConfigStore):
    """The Project Store's compare-and-swap contract, including upsert and delete."""

    def upsert(self, path, content, message):
        current = self.read(path)
        return self.write(path, content, message, expected_sha=current.sha if current else None)

    def delete(self, path, expected_sha, message):
        current = self.read(path)
        if current is None or current.sha != expected_sha:
            raise ConfigStoreHTTPError(409, {"message": "changed"}, path)
        del self.files[path]

OWNER, REPO = "factory-org", "my-app"
TEAM = {"id": "team_1", "slug": "acme", "name": "Acme"}
PROJECT = {
    "id": "prj_1", "name": "my-app", "framework": "nextjs",
    "link": {"type": "github", "org": OWNER, "repo": REPO, "repoId": 123456789, "productionBranch": "main"},
}
COMMIT = "a" * 40


class FakeTransport:
    """One fake for Vercel's OAuth and REST hosts; every call is recorded."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[tuple[str, str, dict | None, dict | None, dict | None]] = []

    def __call__(self, method, url, *, form=None, json=None, headers=None):
        self.calls.append((method, url, form, json, headers))
        return self.handler(method, url, form, json, headers)


class FakeGitHub:
    def __init__(self, files: dict[str, bytes] | None = None, branch: str = "main"):
        self.files = dict(files or {})
        self.branch = branch
        self.writes: list[tuple[str, bytes, str | None]] = []
        self.deleted: list[tuple[str, str]] = []

    def default_branch(self, owner, repo):
        return self.branch

    def file(self, owner, repo, path, ref):
        content = self.files.get(path)
        return None if content is None else {"sha": "sha-" + path, "content": content}

    def commits(self, owner, repo, branch, limit=20):
        return [{"sha": COMMIT, "message": "head", "author": "Dev", "date": "2026-12-12T00:00:00Z"}]

    def commit(self, owner, repo, sha):
        return {"sha": sha, "message": "head"} if sha == COMMIT else None

    def write_file(self, owner, repo, path, content, branch, message, sha=None):
        self.writes.append((path, content, sha))
        self.files[path] = content

    def delete_file(self, owner, repo, path, branch, message, sha):
        self.deleted.append((path, branch))
        self.files.pop(path, None)


def service(tmp_path: Path, transport, github: FakeGitHub | None = None, clock=lambda: 1000.0):
    store = VercelStore(str(tmp_path / "factory.db"))
    records = Records()
    hosting = VercelHostingStore(records)
    return (
        VercelService(store, hosting, owner_token=lambda: (OWNER, "gh-token"), transport=transport,
                      github=lambda token: github or FakeGitHub(), clock=clock),
        store, hosting,
    )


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
    vercel, store, _ = service(tmp_path, transport, clock=lambda: clocks[0])

    started = vercel.sign_in_start()
    assert started["connected"] is False
    assert started["attempt"]["user_code"] == "ABCD-1234"
    assert "device-secret" not in json.dumps(started)

    clocks[0] += 2  # inside the advertised interval: no token request yet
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


def test_an_expired_access_token_is_refreshed_before_a_project_call(tmp_path):
    def handler(method, url, form, body, headers):
        url = url.split("?")[0]
        if url == DISCOVERY_URL:
            return 200, DISCOVERY
        if url.endswith("/login/oauth/token"):
            return 200, {"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600}
        return 200, {"projects": [PROJECT]}

    transport = FakeTransport(handler)
    vercel, store, _ = service(tmp_path, transport, clock=lambda: 2000.0)
    connected(store, expires_at=1000.0)

    listed = vercel.list_projects()
    assert listed["projects"][0]["repo"] == f"{OWNER}/{REPO}"
    assert store.connection()["access_token"] == "access-2"
    assert any((call[4] or {}).get("Authorization") == "Bearer access-2" for call in transport.calls)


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


def test_a_link_must_match_the_repository_and_a_bare_project_is_refused(tmp_path):
    project = {**PROJECT, "link": {**PROJECT["link"], "repo": "other-app"}}
    transport = FakeTransport(lambda method, url, form, body, headers: (200, project))
    vercel, store, _ = service(tmp_path, transport)
    connected(store)
    with pytest.raises(VercelError, match="not factory-org/my-app"):
        vercel.link(REPO, "prj_1")

    unlinked = {**PROJECT, "link": None}
    transport = FakeTransport(lambda method, url, form, body, headers: (200, unlinked))
    vercel, store, _ = service(tmp_path / "b", transport)
    connected(store)
    with pytest.raises(VercelError, match="Connect the Vercel project"):
        vercel.link(REPO, "prj_1")


def test_prepare_writes_the_git_flag_and_removes_the_factory_image_workflow_then_deploy_is_explicit(tmp_path):
    deployments = []

    def handler(method, url, form, body, headers):
        if "/v9/projects/" in url:
            return 200, PROJECT
        if "/v13/deployments" in url and method == "POST":
            deployments.append(body)
            return 200, {"id": "dpl_1", "url": "my-app-abc.vercel.app", "readyState": "QUEUED", "target": "production"}
        if "/v13/deployments/" in url:
            return 200, {"id": "dpl_1", "url": "my-app-abc.vercel.app", "readyState": "READY", "target": "production",
                         "gitSource": {"sha": COMMIT}}
        raise AssertionError(f"unexpected {method} {url}")

    github = FakeGitHub(files={".github/workflows/factory-image.yml": b"name: image\n"})
    vercel, _, _ = service(tmp_path, FakeTransport(handler), github=github)
    connected(vercel.store)
    linked = vercel.link(REPO, "prj_1")
    assert linked["project"]["repo_id"] == "123456789"
    assert linked["warning"] is not None

    with pytest.raises(VercelError) as refused:
        vercel.deploy(REPO, COMMIT)
    assert refused.value.status == 409

    prepared = vercel.prepare(REPO)
    assert set(prepared["changed"]) == {"vercel.json", ".github/workflows/factory-image.yml"}
    assert b'"deploymentEnabled": false' in github.files["vercel.json"]
    assert ".github/workflows/factory-image.yml" not in github.files
    assert github.deleted == [(".github/workflows/factory-image.yml", "main")]

    deployed = vercel.deploy(REPO, COMMIT)
    assert deployed["latest"]["state"] == "QUEUED"
    assert deployments[0]["gitSource"] == {"type": "github", "repoId": 123456789, "ref": "main", "sha": COMMIT}
    refreshed = vercel.refresh_deployment(REPO)
    assert refreshed["latest"]["state"] == "READY"


def test_the_sign_in_routes_map_failures_and_keep_tokens_private(tmp_path):
    store = VercelStore(str(tmp_path / "factory.db"))
    records = Records()
    clocks = [1000.0]
    app = FastAPI()
    app.include_router(create_router(
        store, VercelHostingStore(records), owner_token=lambda: (OWNER, "gh"),
        transport=device_transport(["ready"]), clock=lambda: clocks[0],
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


def test_an_api_401_is_reported_as_an_expired_connection(tmp_path):
    transport = FakeTransport(lambda method, url, form, body, headers: (401, {"error": {"message": "bad token"}}))
    vercel, store, _ = service(tmp_path, transport)
    connected(store)
    with pytest.raises(VercelError) as error:
        vercel.list_projects()
    assert error.value.status == 401
    assert "expired" in str(error.value).lower()
