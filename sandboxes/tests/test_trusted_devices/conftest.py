from __future__ import annotations

import time
from pathlib import Path

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.host_config import _factory_host
from sandbox.trusted_devices import _bundle, _host_access


class FakeConnection:
    host = "factory.example.com"
    user = "root"
    port = 22
    private_key = "-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n-----END OPENSSH PRIVATE KEY-----\n"
    keys: list = []


class FakeClient:
    """A deterministic T3 transport double; never opens a socket."""

    def __init__(self, *, probe_result=None, run_result=None):
        from shared.image import T3_VERSION

        self.probe_result = probe_result or {
            "environment": {
                "environmentId": "env-1",
                "label": "Studio",
                "serverVersion": T3_VERSION,
                "platform": {"os": "linux", "arch": "x64"},
            },
            "device": {
                "hostname": "studio",
                "user": "owner",
                "home": "/home/owner",
                "tools": {"curl": True, "openssl": True, "sshKeygen": True, "ssh": True, "git": True},
            },
            "session": {
                "environmentId": "env-1",
                "httpBaseUrl": "https://studio.example.com",
                "wsBaseUrl": "wss://studio.example.com/ws",
                "accessToken": "session-secret",
                "expiresAt": time.time() + 3600,
            },
            "identity": {"privateJwk": {"kty": "EC", "crv": "P-256", "x": "x", "y": "y", "d": "secret"}},
        }
        self.run_result = run_result or {
            "output": "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n__SF_DEVICE_INSTALLED__ installed\n",
            "exit_code": 0,
            "session": self.probe_result["session"],
            "environment": self.probe_result["environment"],
        }
        self.commands: list[str] = []
        self.probed: list[tuple[str, str | None]] = []
        self.run_origins: list[tuple[str, str | None]] = []

    def probe(self, pairing_url, *, tailnet_origin=None):
        self.probed.append((pairing_url, tailnet_origin))
        return self.probe_result

    def run(self, origin, identity, session, command, timeout=180, *, tailnet_origin=None):
        self.commands.append(command)
        self.run_origins.append((origin, tailnet_origin))
        return self.run_result


@pytest.fixture
def store(tmp_path: Path) -> FactoryStateStore:
    return FactoryStateStore(db_path=tmp_path / "factory.db")


@pytest.fixture
def factory(monkeypatch, tmp_path):
    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    monkeypatch.setattr(_bundle, "github_org", lambda: "acme")
    monkeypatch.setattr("sandbox.github_app._runtime.connection_ready", lambda: True)
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example.com")
    added: list[tuple[str, str]] = []
    removed: list[str] = []
    monkeypatch.setattr(_host_access, "add_key", lambda device_id, key: added.append((device_id, key)))
    monkeypatch.setattr(_host_access, "remove_key", lambda device_id: removed.append(device_id))
    return {"added": added, "removed": removed}


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()
