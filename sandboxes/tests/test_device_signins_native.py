"""Cross-module Device Sign-in contract against isolated native T3 Code."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sandbox._auth import check_authentication
from sandbox.apps import FactoryStateStore
from sandbox.device_signins import _store as device_store
from sandbox.device_signins import create_router
from sandbox.device_signins._models import DeviceRecord
from sandbox.t3_connect import _state as connect_state
from sandbox.t3_device_client import DeviceClient
from shared.image import T3_VERSION

NATIVE_T3 = "/opt/t3/t3" if Path("/opt/t3/t3").is_file() else shutil.which("t3")
FIXTURE = Path(__file__).parent / "fixtures/device_signins_tls_proxy.mjs"
ENVIRONMENT = "device-signins-native-target"
_REAL_HTTP_REQUEST = httpx.HTTPTransport.handle_request


def _port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _run(command: list[str], env: dict[str, str], *, input: str | None = None) -> str:
    result = subprocess.run(command, text=True, input=input, capture_output=True,
                            check=True, timeout=30, env=env)
    return result.stdout.strip()


pytestmark = pytest.mark.native_t3


@pytest.mark.skipif(not NATIVE_T3, reason="native T3 Code binary is not installed")
@pytest.mark.skipif(not shutil.which("node") or not shutil.which("openssl"), reason="Node and OpenSSL are required")
def test_factory_device_refresh_uses_real_node_transport_and_isolated_native_t3(tmp_path, monkeypatch):
    """Catch route/auth, target binding, RPC, stream reconciliation, and removal regressions."""
    # This test's explicit external boundary is an ephemeral loopback-only proxy/native server.
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _REAL_HTTP_REQUEST)
    secret_name = re.compile(r"TOKEN|SECRET|PASSWORD|CREDENTIAL|API_KEY|PRIVATE_KEY", re.IGNORECASE)
    for name in list(os.environ):
        if secret_name.search(name) or name in {"T3CODE_HOME", "T3_HOME", "NODE_OPTIONS", "NODE_EXTRA_CA_CERTS"}:
            monkeypatch.delenv(name, raising=False)
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    monkeypatch.setenv("HOME", str(isolated_home))
    version = _run([NATIVE_T3, "--version"], dict(os.environ))
    if T3_VERSION not in version:
        pytest.skip(f"native T3 {T3_VERSION}, the pinned version, required; found {version}")

    base = tmp_path / "t3"
    (base / "userdata").mkdir(parents=True)
    instances = {name: {"driver": name, "enabled": False, "binaryPath": "/bin/false"}
                 for name in ("claudeAgent", "antigravity", "opencode", "cursor", "grok", "fx", "kiro", "muse", "pi")}
    instances.update({
        "codex": {"driver": "codex", "enabled": True, "binaryPath": "/bin/false",
                  "homePath": str(tmp_path / "managed-home"), "config": {"setupMode": "managed"}},
        "codex-manual": {"driver": "codex", "enabled": True, "binaryPath": "/bin/false",
                         "homePath": str(tmp_path / "manual-home"), "config": {"setupMode": "existing"}},
    })
    (base / "userdata/settings.json").write_text(json.dumps({
        "providerInstances": instances, "enableProviderUpdateChecks": False,
        "autoResumeLimitedThreads": False, "snoozeLimitedThreads": False,
    }))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env = dict(os.environ)
    native_port = _port()
    server = proxy = None
    server_log = (tmp_path / "native.log").open("w")
    proxy_log = (tmp_path / "proxy.log").open("w")
    try:
        server = subprocess.Popen([NATIVE_T3, "serve", "--base-dir", str(base), "--port", str(native_port),
                                   "--host", "127.0.0.1", "--no-browser"], cwd=workspace, env=env,
                                  stdout=server_log, stderr=server_log, start_new_session=True)
        deadline = time.monotonic() + 30
        while not (base / "userdata/server-runtime.json").exists():
            assert server.poll() is None, "isolated native T3 server exited during startup"
            assert time.monotonic() < deadline, "isolated native T3 server startup timed out"
            time.sleep(0.1)

        ca = tmp_path / "fixture-ca.pem"
        key = tmp_path / "fixture-ca.key"
        _run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
              "-out", str(ca), "-days", "1", "-subj", "/CN=localhost",
              "-addext", "subjectAltName=DNS:localhost", "-addext", "basicConstraints=critical,CA:TRUE"], env)
        proxy = subprocess.Popen(["node", str(FIXTURE), str(key), str(ca), str(native_port)], env=env,
                                 stdout=subprocess.PIPE, stderr=proxy_log, text=True, start_new_session=True)
        proxy_port = int(proxy.stdout.readline().strip())
        origin = f"https://localhost:{proxy_port}"
        monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(ca))
        env["NODE_EXTRA_CA_CERTS"] = str(ca)
        tls = ssl.create_default_context(cafile=str(ca))
        descriptor = httpx.get(f"{origin}/.well-known/t3/environment", verify=tls, timeout=5).json()
        environment_id = descriptor["environmentId"]

        identity = DeviceClient().new_identity()
        pairing = json.loads(_run([NATIVE_T3, "auth", "pairing", "create", "--base-dir", str(base), "--json",
                                   "--scope", "providers:manage", "--scope", "orchestration:read"], env))
        token_url = f"{origin}/oauth/token"
        proof = _run(["node", str(FIXTURE), "proof"], env,
                     input=json.dumps({"identity": identity, "url": token_url}))
        token_response = httpx.post(token_url, verify=tls, headers={"DPoP": proof}, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": pairing["credential"],
            "subject_token_type": "urn:t3:params:oauth:token-type:environment-bootstrap",
            "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "scope": "providers:manage orchestration:read", "client_label": "Factory integration test",
            "client_device_type": "bot", "client_os": "linux",
        }, timeout=10)
        assert token_response.status_code == 200, token_response.text
        target_token = token_response.json()["access_token"]
        session = {"environmentId": environment_id, "httpBaseUrl": origin,
                   "wsBaseUrl": f"wss://localhost:{proxy_port}/ws", "accessToken": target_token,
                   "expiresAt": (int(time.time()) + 3000) * 1000}

        store = FactoryStateStore(db_path=tmp_path / "factory.db")
        connect_state.modify(store, lambda state: state.model_copy(update={
            "account_user_id": "fixture-account", "access_token": "fixture-connect-token",
            "refresh_token": "unused-fixture-refresh", "token_expires_at": time.time() + 3000,
        }))
        device_record = DeviceRecord(id="fixture-device", environment_id=environment_id,
                                     name="Isolated native target", identity=identity, session=session,
                                     account_user_id="fixture-account")
        device_store.modify(store, lambda state: (state.devices.append(device_record) or state))

        class DiscoveryFixture(DeviceClient):
            def discover(self, _access_token):
                return [{"environment_id": environment_id, "name": "Isolated native target"}]

        app = FastAPI()
        app.include_router(create_router(lambda: store, client_factory=DiscoveryFixture,
                                         protocol_factory=object), dependencies=[Depends(check_authentication)])
        monkeypatch.setenv("WEB_UI_USERNAME", "operator")
        monkeypatch.setenv("WEB_UI_PASSWORD", "fixture-password")
        with TestClient(app) as client:
            assert client.get("/api/device-sign-ins/hosts").status_code == 401
            assert client.get("/api/device-sign-ins/hosts", headers={"Authorization": "Bearer fixture"}).status_code == 401
            client.auth = ("operator", "fixture-password")
            hosts = client.get("/api/device-sign-ins/hosts").json()["hosts"]
            assert hosts == [{"environment_id": environment_id, "name": "Isolated native target"}]
            enrolled = client.post("/api/device-sign-ins", json={"environment_id": environment_id})
            assert enrolled.status_code == 201, (
                f"{enrolled.text}; sanitized proxy trace: {(tmp_path / 'proxy.log').read_text()}"
            )
            device = enrolled.json()
            assert device["environment_id"] == environment_id
            assert device["status"] == "ready"
            assert [row["instance_id"] for row in device["instances"]] == ["codex", "codex-manual"]
            assert next(row for row in device["instances"] if row["instance_id"] == "codex")["managed"] is True
            assert next(row for row in device["instances"] if row["instance_id"] == "codex-manual")["managed"] is False

            manual_rejected = client.post(
                f"/api/device-sign-ins/{device['id']}/login",
                json={"instance_id": "codex-manual", "replace": True},
            )
            assert manual_rejected.status_code == 400

            def seed_stale_attempt(state):
                row = state.devices[0]
                row.session = session
                row.attempt = {"id": "stale-local-attempt", "instance_id": "codex", "phase": "waiting",
                               "authorization_url": "https://auth.openai.com/authorize?state=stale",
                               "expires_at": None, "error": None,
                               "remote_flow_id": "stale-native-flow"}
                return state

            device_store.modify(store, seed_stale_attempt)
            cancelled = client.post(
                f"/api/device-sign-ins/{device['id']}/cancel",
                json={"attempt_id": "stale-local-attempt"},
            )
            assert cancelled.status_code == 409
            refreshed = client.post(f"/api/device-sign-ins/{device['id']}/refresh")
            assert refreshed.status_code == 200, refreshed.text
            result = refreshed.json()
            assert result["environment_id"] == environment_id
            assert result["status"] == "ready"
            # Real T3 rejects cancel on inactive flow and subscribe returns safe idle; never claim success.
            assert result["attempt"]["phase"] == "interrupted"
            assert result["attempt"]["authorization_url"] is None

            signed_out = client.post(
                f"/api/device-sign-ins/{device['id']}/sign-out",
                json={"instance_id": "codex", "confirmed": True},
            )
            assert signed_out.status_code == 200, signed_out.text
            assert next(row for row in signed_out.json()["instances"] if row["instance_id"] == "codex")["signed_in"] is False

            removed = client.delete(f"/api/device-sign-ins/{device['id']}")
            assert removed.status_code == 200, removed.text
            assert removed.json()["status"] == "removed"
            assert removed.json()["revocation_status"] == "unverified"

        # Factory removal erases its saved credentials while the native T3 client remains authorized.
        still_authorized = DeviceClient().operate("fixture-connect-token", environment_id, identity, session, "inspect")
        assert still_authorized["session"]["environmentId"] == environment_id
        assert still_authorized["instances"]
    finally:
        _stop(proxy)
        _stop(server)
        if proxy and proxy.stdout:
            proxy.stdout.close()
        proxy_log.close()
        server_log.close()
