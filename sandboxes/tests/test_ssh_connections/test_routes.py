"""Backend route tests for per-sandbox password-based SSH Connections."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import stat
from types import SimpleNamespace
import warnings
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from sandbox.ssh_connections._paths import DROP_IN_CONTENT
from sandbox.web import app
from test_ssh_connections.support import SandboxHarness

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import crypt

USERNAME_RE = re.compile(r"^sf-[0-9a-f]{8}$")
PASSWORD_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")


@pytest.fixture
def client():
    with patch.dict(os.environ, {"WEB_UI_USERNAME": "testadmin", "WEB_UI_PASSWORD": "testpassword"}):
        auth = base64.b64encode(b"testadmin:testpassword").decode("ascii")
        yield TestClient(app, headers={"Authorization": f"Basic {auth}"})


@pytest.fixture
def harness(tmp_path):
    sb = SandboxHarness(tmp_path)
    sb.start_reload_target()
    try:
        yield sb
    finally:
        sb.stop()


@pytest.fixture
def modal_sandbox(harness):
    with (
        patch("sandbox.ssh_connections._service._non_modal_reason", return_value=None),
        patch("sandbox.ssh_connections._service.lookup_sandbox", return_value=(harness, "default", None)),
    ):
        yield harness


def test_get_post_delete_roundtrip_and_no_store(client, modal_sandbox, caplog):
    caplog.set_level("DEBUG")
    Path(os.environ["FACTORY_STATE_DB_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    from sandbox.apps._store import get_default_store
    get_default_store()

    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    empty = client.get(base)
    assert empty.status_code == 200
    assert empty.headers["Cache-Control"] == "no-store"
    assert empty.json() == {"sandbox_id": "sb-ssh-1", "available": True, "reason": None, "connections": []}

    created = client.post(base)
    assert created.status_code == 200
    assert created.headers["Cache-Control"] == "no-store"
    entry = created.json()
    assert set(entry) == {"username", "host", "port", "password", "created_at", "command"}
    assert USERNAME_RE.fullmatch(entry["username"])
    assert PASSWORD_RE.fullmatch(entry["password"])
    assert entry["host"] == "ssh.example.modal.host"
    assert entry["port"] == 43210
    assert entry["command"] == f"ssh {entry['username']}@ssh.example.modal.host -p 43210"
    assert entry["created_at"]

    store = modal_sandbox.root / "etc/factory/ssh-connections.json"
    assert stat.S_IMODE(store.stat().st_mode) == 0o600
    records = json.loads(store.read_text(encoding="utf-8"))
    assert records == [{"username": entry["username"], "password": entry["password"], "created_at": entry["created_at"]}]

    passwd = (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8")
    assert f"{entry['username']}:x:0:0::/root:/bin/bash\n" in passwd
    shadow = (modal_sandbox.root / "etc/shadow").read_text(encoding="utf-8")
    hashed = next(line.split(":", 2)[1] for line in shadow.splitlines() if line.startswith(entry["username"] + ":"))
    assert hashed.startswith("$6$")
    assert crypt.crypt(entry["password"], hashed) == hashed
    assert (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").read_text(encoding="utf-8") == DROP_IN_CONTENT

    listed = client.get(base)
    assert listed.status_code == 200
    assert listed.headers["Cache-Control"] == "no-store"
    assert listed.json()["connections"] == [entry]

    db_bytes = Path(os.environ["FACTORY_STATE_DB_PATH"]).read_bytes()
    assert entry["password"].encode() not in db_bytes
    assert entry["password"] not in caplog.text
    assert all(entry["password"] not in str(call) for call in modal_sandbox.exec_calls)

    deleted = client.delete(base, params={"username": entry["username"]})
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "username": entry["username"]}
    assert json.loads(store.read_text(encoding="utf-8")) == []
    assert entry["username"] not in (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8")
    assert entry["username"] not in (modal_sandbox.root / "etc/shadow").read_text(encoding="utf-8")
    assert "root:x:0:0:root:/root:/bin/bash\n" in (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8")
    assert not (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").exists()


def test_multiple_connections_delete_one_only_then_remove_drop_in_on_last(client, modal_sandbox):
    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    first = client.post(base).json()
    second = client.post(base).json()
    assert first["username"] != second["username"]
    assert first["password"] != second["password"]
    assert [item["username"] for item in client.get(base).json()["connections"]] == [
        first["username"], second["username"],
    ]

    assert client.delete(base, params={"username": first["username"]}).status_code == 200
    remaining = client.get(base).json()["connections"]
    assert [item["username"] for item in remaining] == [second["username"]]
    assert (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").is_file()
    assert "root:x:0:0:root:/root:/bin/bash\n" in (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8")

    assert client.delete(base, params={"username": second["username"]}).status_code == 200
    assert client.get(base).json()["connections"] == []
    assert not (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").exists()


def test_missing_sandbox_returns_404_for_all_methods(client, modal_sandbox):
    with patch("sandbox.ssh_connections._service.lookup_sandbox", return_value=(None, None, "Sandbox not found")):
        base = "/api/sandboxes/sb-missing/ssh-connections"
        assert client.get(base).status_code == 404
        assert client.post(base).status_code == 404
        assert client.delete(base, params={"username": "sf-12345678"}).status_code == 404


def test_unknown_username_returns_404_and_invalid_username_returns_400(client, modal_sandbox):
    client.post("/api/sandboxes/sb-ssh-1/ssh-connections")
    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    unknown = client.delete(base, params={"username": "sf-deadbeef"})
    assert unknown.status_code == 404
    assert client.delete(base, params={"username": "root"}).status_code == 400
    assert client.delete(base, params={"username": "sf-1234567G"}).status_code == 400
    assert client.delete(base, params={"username": "../etc/passwd"}).status_code == 400


def test_stopped_sandbox_and_missing_tunnel_return_409(client, modal_sandbox):
    modal_sandbox.poll_result = 137
    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    assert client.get(base).json()["available"] is False
    assert client.post(base).status_code == 409
    assert client.delete(base, params={"username": "sf-12345678"}).status_code == 409

    modal_sandbox.poll_result = None
    modal_sandbox.tunnel_url = None
    modal_sandbox.tunnel_socket = None
    unavailable = client.get(base)
    assert unavailable.status_code == 200
    assert unavailable.json()["available"] is False
    assert "port 22" in (unavailable.json()["reason"] or "")
    assert client.post(base).status_code == 409


def test_non_modal_backend_is_rejected_cleanly(client, harness):
    def backend(_store, sandbox_id):
        return "docker" if sandbox_id == "docker-sb-1" else "openshell"

    with (
        patch("sandbox.apps._store.get_default_store", return_value=SimpleNamespace()),
        patch("sandbox.sandbox_backend.sandbox_backend", side_effect=backend),
        patch("sandbox.ssh_connections._service.lookup_sandbox") as mock_lookup,
    ):
        base = "/api/sandboxes/docker-sb-1/ssh-connections"
        get = client.get(base)
        assert get.status_code == 200
        assert get.json()["available"] is False
        assert "Modal" in (get.json()["reason"] or "")
        assert client.post(base).status_code == 409
        assert client.delete(base, params={"username": "sf-12345678"}).status_code == 409
        assert client.post("/api/sandboxes/openshell-sb-2/ssh-connections").status_code == 409
        mock_lookup.assert_not_called()


@pytest.mark.parametrize(
    ("tunnel_url", "tcp_socket", "expected"),
    [
        ("tcp://ssh-url.modal.host:41234", None, ("ssh-url.modal.host", 41234)),
        ("ssh-socket.modal.host:51234", ("ssh-socket.modal.host", 51234), ("ssh-socket.modal.host", 51234)),
        (None, ("ssh-tuple.modal.host", 61234), ("ssh-tuple.modal.host", 61234)),
        ("tcp://bad-url", ("valid.modal.host", 27123), ("valid.modal.host", 27123)),
    ],
)
def test_tunnel_resolution_accepts_tcp_url_and_socket_forms(
    client, modal_sandbox, tunnel_url, tcp_socket, expected,
):
    modal_sandbox.tunnel_url = tunnel_url
    modal_sandbox.tunnel_socket = tcp_socket
    entry = client.post("/api/sandboxes/sb-ssh-1/ssh-connections").json()
    assert (entry["host"], entry["port"]) == expected
    assert entry["command"] == f"ssh {entry['username']}@{expected[0]} -p {expected[1]}"


def test_invalid_tunnel_form_is_unavailable(client, modal_sandbox):
    modal_sandbox.tunnel_url = "tcp://no-port"
    modal_sandbox.tunnel_socket = None
    assert client.get("/api/sandboxes/sb-ssh-1/ssh-connections").json()["available"] is False
    assert client.post("/api/sandboxes/sb-ssh-1/ssh-connections").status_code == 409


def test_runtime_exec_failure_returns_502_without_leaking_output(client, modal_sandbox, caplog):
    caplog.set_level("DEBUG")
    modal_sandbox.fail_exec = True
    result = client.post("/api/sandboxes/sb-ssh-1/ssh-connections")
    assert result.status_code == 502
    assert "synthetic exec failure" not in result.json()["detail"]
    assert "synthetic exec failure" not in caplog.text


def test_sshd_validation_failure_rolls_back_and_returns_502(client, modal_sandbox):
    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    modal_sandbox.sshd_deny = True
    failed = client.post(base)
    assert failed.status_code == 502
    assert not (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").exists()
    assert not (modal_sandbox.root / "etc/factory/ssh-connections.json").exists()
    assert (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8") == "root:x:0:0:root:/root:/bin/bash\n"

    modal_sandbox.sshd_deny = False
    created = client.post(base)
    assert created.status_code == 200
    modal_sandbox.sshd_deny = True
    refused = client.delete(base, params={"username": created.json()["username"]})
    assert refused.status_code == 502
    assert (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").read_text(encoding="utf-8") == DROP_IN_CONTENT
    assert created.json()["username"] in (modal_sandbox.root / "etc/passwd").read_text(encoding="utf-8")


def test_router_is_registered_in_authenticated_backend():
    path = "/api/sandboxes/{sandbox_id}/ssh-connections"
    operations = app.openapi()["paths"][path]
    assert {"get", "post", "delete"} <= set(operations)
    assert operations["get"]["tags"] == ["ssh-connections"]
    assert "profile" in {param["name"] for param in operations["get"]["parameters"]}
    assert "username" in {param["name"] for param in operations["delete"]["parameters"]}


def test_reload_failure_maps_create_and_delete_to_502_and_rolls_back(client, modal_sandbox):
    base = "/api/sandboxes/sb-ssh-1/ssh-connections"
    before = (
        (modal_sandbox.root / "etc/passwd").read_bytes(),
        (modal_sandbox.root / "etc/shadow").read_bytes(),
    )
    (modal_sandbox.root / "run/sshd.pid").unlink()
    assert client.post(base).status_code == 502
    assert not (modal_sandbox.root / "etc/factory/ssh-connections.json").exists()
    assert (
        (modal_sandbox.root / "etc/passwd").read_bytes(),
        (modal_sandbox.root / "etc/shadow").read_bytes(),
    ) == before

    modal_sandbox.stop()
    modal_sandbox.start_reload_target()
    created = client.post(base)
    assert created.status_code == 200
    username = created.json()["username"]
    (modal_sandbox.root / "run/sshd.pid").unlink()
    before_delete = (
        (modal_sandbox.root / "etc/passwd").read_bytes(),
        (modal_sandbox.root / "etc/shadow").read_bytes(),
        (modal_sandbox.root / "etc/factory/ssh-connections.json").read_bytes(),
        (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").read_bytes(),
    )
    deleted = client.delete(base, params={"username": username})
    assert deleted.status_code == 502
    assert "reload failed" in deleted.json()["detail"].lower()
    assert (
        (modal_sandbox.root / "etc/passwd").read_bytes(),
        (modal_sandbox.root / "etc/shadow").read_bytes(),
        (modal_sandbox.root / "etc/factory/ssh-connections.json").read_bytes(),
        (modal_sandbox.root / "etc/ssh/sshd_config.d/00-sf-connections.conf").read_bytes(),
    ) == before_delete
