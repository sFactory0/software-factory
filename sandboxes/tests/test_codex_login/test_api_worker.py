"""Authentication boundary and real subprocess RPC login without a provider account."""

import base64
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from sandbox.apps._store import set_default_store
from sandbox.codex_login import _routes, execute_login
from sandbox.codex_profiles import AUTH_FILE, prepare_profile
from sandbox.core import LaunchRequest
from sandbox.web import create_app


@pytest.fixture
def api(pool, monkeypatch):
    set_default_store(pool.client)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    dispatched = []
    monkeypatch.setattr(_routes, "_dispatch", lambda *args: dispatched.append(args))
    with TestClient(create_app()) as client:
        client.headers["Authorization"] = "Basic " + base64.b64encode(b"operator:password").decode()
        yield client, dispatched
    set_default_store(None)


def test_login_requires_operator_auth_and_repeated_start_dispatches_once(api):
    client, dispatched = api
    assert client.post("/api/codex-admin/A/login", json={}, headers={"Authorization": "Bearer sandbox-status"}).status_code == 401
    first = client.post("/api/codex-admin/A/login", json={})
    again = client.post("/api/codex-admin/A/login", json={})
    assert first.status_code == again.status_code == 202
    assert first.json()["id"] == again.json()["id"]
    assert len(dispatched) == 1
    assert client.get("/api/codex-admin").json()["profiles"][0]["attempt"]["id"] == first.json()["id"]
    assert client.post(f"/api/codex-admin/A/login/{first.json()['id']}/cancel", json={}).json()["status"] == "cancelled"
    assert client.get("/api/codex/profiles").status_code == 401  # Legacy Bearer contract is independent.


def test_dispatch_failure_releases_reservation_without_replacing_auth(api, pool, monkeypatch):
    client, _ = api
    pool.volume().files[AUTH_FILE] = b"old-session"
    def fail(*args):
        raise RuntimeError("private dispatcher detail")
    monkeypatch.setattr(_routes, "_dispatch", fail)
    response = client.post("/api/codex-admin/A/login", json={})
    assert response.status_code == 503
    assert "private" not in response.text
    row = client.get("/api/codex-admin").json()["profiles"][0]
    assert row["state"] == "available"
    assert row["attempt"]["status"] == "failed"
    assert pool.volume().files[AUTH_FILE] == b"old-session"


def test_selected_scope_and_busy_owner_are_enforced_by_api(api, pool):
    client, _ = api
    pool.volume().files["/owner.json"] = b"owner"
    assert client.post("/api/codex-admin/A/login", json={}).status_code == 409
    assert client.post("/api/codex-admin/A/login", json={"profile": "two"}).status_code == 202
    assert client.get("/api/codex-admin?profile=all").status_code == 400
    assert client.post("/api/codex-admin/A/login", json={"testing": True}).status_code == 202


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    cli = binary_dir / "codex"
    cli.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert "OPENAI_API_KEY" not in os.environ
home = Path(os.environ["CODEX_HOME"])
for line in sys.stdin:
    data = json.loads(line)
    method = data['method']
    if method == 'initialized':
        continue
    if method == 'initialize':
        result = {}
    elif method == 'account/login/start':
        assert data['params']['type'] == 'chatgptDeviceCode'
        result = {'verificationUrl':'https://auth.openai.com/codex/device','userCode':'ABCD-1234','loginId':'test-login'}
        # Completion can arrive before the RPC response.
        print(json.dumps({'method':'account/login/completed','params':{'loginId':'test-login','success':True}}), flush=True)
        (home/'auth.json').write_text(json.dumps({'tokens':{'access_token':'private-access','refresh_token':'private-refresh'}}))
    elif method == 'account/read':
        result = {'account':{'type':'chatgpt','email':'alice@example.test'}}
    else:
        raise RuntimeError(method)
    print(json.dumps({'id':data['id'],'result':result}), flush=True)
''')
    cli.chmod(0o755)
    import os
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    return cli


def test_worker_uses_structured_device_rpc_and_publishes_after_success(pool, fake_codex):
    attempt = pool.op("start", label="B")["attempt"]
    execute_login(pool.client, {}, "B", attempt["id"])
    row = pool.op("status")["profiles"][1]
    assert row["attempt"]["status"] == "succeeded"
    assert row["account"] == "alice@example.test"
    assert json.loads(pool.volume("B").files[AUTH_FILE])["tokens"]["access_token"] == "private-access"
    assert "private-access" not in json.dumps(row)


def test_worker_failure_is_sanitized_and_leaves_previous_signin(pool, fake_codex):
    fake_codex.write_text('#!/bin/sh\necho "sensitive provider error"\nexit 1\n')
    pool.volume().files[AUTH_FILE] = b"old-session"
    attempt = pool.op("start")["attempt"]
    execute_login(pool.client, {}, "A", attempt["id"])
    row = pool.op("status")["profiles"][0]
    assert row["attempt"]["status"] == "failed"
    assert "sensitive" not in json.dumps(row)
    assert pool.volume().files[AUTH_FILE] == b"old-session"


def test_cli_reserves_via_backend_and_mounts_only_reserved_volume(api, pool, monkeypatch):
    client, _ = api
    from sandbox.codex_login import _launcher
    class HTTP:
        def post(self, url, **kwargs):
            return client.post("/api/codex-admin/sandbox/reserve", json=kwargs["json"])
    monkeypatch.setattr(_launcher, "httpx", HTTP())
    config = {"CODEX_PROFILE_VOLUME_PREFIX": "profiles", "MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example",
              "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}
    # The first profile is being authenticated; the CLI must attach C instead.
    pool.op("start")
    env, volumes, tags = {}, {}, {"instance_name": "new-sandbox", "app_name": "repo"}
    volume = pool.volume("C")
    volume.with_mount_options = lambda **_: volume
    selected = prepare_profile(config, LaunchRequest(repo="repo", profile="one"), "one", env, volumes, tags)
    assert selected.label == "C"
    assert env["CODEX_PROFILE"] == "C"
    assert list(volumes) == ["/root/.codex-profile"]
    with pytest.raises(ValueError, match="unavailable"):
        pool.op("start", label="C")


def test_status_reads_avoid_locked_operation_unless_reconcile_needed(api, pool, monkeypatch):
    client, _ = api
    op_calls = []
    real_op = pool.client.codex_profile_operation

    def spy_op(action, scope, **kwargs):
        op_calls.append(action)
        return real_op(action, scope, **kwargs)

    monkeypatch.setattr(pool.client, "codex_profile_operation", spy_op)

    assert client.get("/api/codex-admin").status_code == 200
    assert op_calls == []

    assert client.post("/api/codex-admin/A/login", json={}).status_code == 202
    op_calls.clear()
    active = client.get("/api/codex-admin")
    assert active.status_code == 200
    assert active.json()["profiles"][0]["state"] == "login"
    assert op_calls == []

    import sqlite3

    key = hashlib.sha256(pool.volume("A").object_id.encode()).hexdigest()
    op_calls.clear()
    with sqlite3.connect(pool.store.db_path) as conn:
        raw = conn.execute("SELECT data_json FROM codex_records WHERE record_key = ?", (key,)).fetchone()[0]
        record = json.loads(raw)
        record["lease_until"] = "2020-01-01T00:00:00+00:00"
        conn.execute(
            "UPDATE codex_records SET lease_until = ?, data_json = ? WHERE record_key = ?",
            ("2020-01-01T00:00:00+00:00", json.dumps(record), key),
        )

    reconciled = client.get("/api/codex-admin")
    assert reconciled.status_code == 200
    assert op_calls == ["status"]
    assert reconciled.json()["profiles"][0]["attempt"]["status"] == "expired"
