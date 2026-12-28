"""Automatic Connect over Tailscale SSH and Trusted Device T3Code links (ADR 0205)."""

from __future__ import annotations

import json
import time

import pytest

from sandbox.trusted_devices import (
    _client_links,
    _service,
    _state,
    _tailscale_connect,
    _tailscale_service,
)
from sandbox.trusted_devices._models import DeviceRecord, DeviceState, TrustedDeviceError

from .conftest import FakeClient
from .test_tailscale import direct_peer

pytestmark = pytest.mark.slow_sandbox

LINK_OUTPUT = f"{_client_links.LINK_BEGIN}\n" + json.dumps({
    "id": "link-1",
    "credential": "LINK-TOKEN-1234",
    "label": "Trusted Device Pairing",
    "expiresAt": "2026-12-13T10:00:00Z",
    "pairUrl": "https://studio.example.com/pair#token=LINK-TOKEN-1234",
}) + f"\n{_client_links.LINK_END}\n"


def _record(**overrides) -> DeviceRecord:
    value = DeviceRecord(
        id="a" * 32,
        name="studio",
        environment_id="env-1",
        origin="https://studio.example.com",
        identity={"privateJwk": {"kty": "EC", "crv": "P-256", "x": "x", "y": "y", "d": "secret"}},
        session={"environmentId": "env-1", "httpBaseUrl": "https://studio.example.com", "accessToken": "secret", "expiresAt": time.time() + 3600},
        access_state="installed",
        status="ready",
    )
    return value.model_copy(update=overrides)


def _add(store, row: DeviceRecord) -> None:
    def add(state: DeviceState) -> DeviceState:
        state.devices = [row]
        return state

    _state.modify(store, add)


def test_username_derives_from_the_tailscale_owner_and_rejects_a_shell_name():
    peer = direct_peer()
    assert _tailscale_connect.username("", peer) == "owner"
    assert _tailscale_connect.username("alice", peer) == "alice"
    with pytest.raises(TrustedDeviceError):
        _tailscale_connect.username("owner; rm -rf /", peer)


def test_pairing_command_uses_tailscale_ssh_and_a_24_hour_url():
    command = _tailscale_connect.pairing_command("owner", "100.64.0.9")
    assert "ssh -T" in command
    assert "owner@100.64.0.9" in command
    assert "--tailscale" not in command
    assert "--ttl 24h" in command
    assert "Factory Enrollment" in command
    assert "__SF_T3_MISSING__" not in command
    assert "MISSING__" in command


def test_parse_pairing_url_moves_a_lan_url_to_the_peer_tailscale_address():
    peer = direct_peer()
    url = _tailscale_connect.parse_pairing_url(
        "Pairing URL: http://172.20.9.142:3777/pair#token=abc123\nToken: abc123\n", peer,
    )
    assert url == "http://100.64.0.9:3777/pair#token=abc123"

    app = "App link: t3code://pair?pairingUrl=http%3A%2F%2F172.20.9.142%3A3777%2Fpair%23token%3Dabc123"
    assert _tailscale_connect.parse_pairing_url(app, peer) == "http://100.64.0.9:3777/pair#token=abc123"

    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_connect.parse_pairing_url("Pairing URL: http://127.0.0.1:3777/pair#token=abc123", peer)
    assert "not accepting tailnet connections" in str(error.value)
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_connect.parse_pairing_url("Pairing URL: https://studio.tail.ts.net/pair#token=abc123", peer)
    assert "plain HTTP" in str(error.value)
    with pytest.raises(TrustedDeviceError):
        _tailscale_connect.parse_pairing_url("Token: abc123", peer)
    with pytest.raises(TrustedDeviceError):
        _tailscale_connect.parse_pairing_url("Pairing URL: http://172.20.9.142:3777/pair", peer)


def test_create_pairing_url_runs_on_the_host_and_reports_missing_t3(monkeypatch):
    calls: list[str] = []

    def run(command, *, timeout=20, stdin=None):
        calls.append(command)
        return "Pairing URL: http://172.20.9.142:3777/pair#token=abc123\n"

    monkeypatch.setattr(_tailscale_connect._host_access, "run", run)
    assert _tailscale_connect.create_pairing_url(direct_peer(), "owner") == "http://100.64.0.9:3777/pair#token=abc123"
    assert "owner@100.64.0.9" in calls[0]

    monkeypatch.setattr(_tailscale_connect._host_access, "run", lambda *args, **kwargs: _tailscale_connect.MISSING_T3)
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_connect.create_pairing_url(direct_peer(), "owner")
    assert "t3" in str(error.value)


def test_connect_mints_a_url_for_the_scanned_peer_and_runs_the_probe(store, monkeypatch):
    peer = direct_peer()
    calls: list[tuple] = []
    monkeypatch.setattr(_tailscale_service, "connectable_peer", lambda store, device_id: peer)
    monkeypatch.setattr(_tailscale_service, "linked_device", lambda store, peer: None)
    monkeypatch.setattr(_tailscale_connect, "create_pairing_url", lambda peer, user: calls.append((peer, user)) or "http://100.64.0.9:3777/pair#token=abc123")
    monkeypatch.setattr(_service, "probe", lambda store, url, tailscale_device_id=None, client=None: {"device": {"id": "pending"}, "available": {}})
    result = _client_links.connect(store, "n123", "owner")
    assert result["device"]["id"] == "pending"
    assert calls == [(peer, "owner")]


def test_connect_refuses_an_already_linked_device_before_minting(store, monkeypatch):
    peer = direct_peer()
    existing = _record()
    monkeypatch.setattr(_tailscale_service, "connectable_peer", lambda store, device_id: peer)
    monkeypatch.setattr(_tailscale_service, "linked_device", lambda store, peer: existing)
    minted: list[bool] = []
    monkeypatch.setattr(_tailscale_connect, "create_pairing_url", lambda *args: minted.append(True) or "")
    with pytest.raises(TrustedDeviceError) as error:
        _client_links.connect(store, "n123", "owner")
    assert "already connected" in str(error.value)
    assert minted == []


def test_t3_link_uses_the_saved_session_and_returns_a_24_hour_url(store, client):
    _add(store, _record())
    client.run_result = {"output": LINK_OUTPUT, "exit_code": 0, "session": client.probe_result["session"]}
    entry = _client_links.t3_link(store, "a" * 32, client=client)
    assert entry["url"] == "https://studio.example.com/pair#token=LINK-TOKEN-1234"
    assert entry["status"] == "active"
    assert entry["expires_at"] == "2026-12-13T10:00:00Z"
    command = client.commands[-1]
    assert "--ttl 24h" in command
    assert "--base-url https://studio.example.com" in command
    assert "Trusted Device Pairing" in command
    assert "__SF_T3_LINK_BEGIN__" not in command


def test_t3_link_updates_the_saved_session(store, client):
    _add(store, _record())
    renewed = {**client.probe_result["session"], "accessToken": "new-session"}
    client.run_result = {"output": LINK_OUTPUT, "exit_code": 0, "session": renewed}
    _client_links.t3_link(store, "a" * 32, client=client)
    assert next(item for item in _state.read(store).devices if item.id == "a" * 32).session["accessToken"] == "new-session"


def test_t3_link_requires_a_saved_session(store, client):
    _add(store, _record(session=None))
    with pytest.raises(TrustedDeviceError) as error:
        _client_links.t3_link(store, "a" * 32, client=client)
    assert "Connect the device" in str(error.value)
    assert client.commands == []


def test_t3_link_refuses_a_device_being_removed(store, client):
    _add(store, _record(access_state="removing"))
    with pytest.raises(TrustedDeviceError) as error:
        _client_links.t3_link(store, "a" * 32, client=client)
    assert "being removed" in str(error.value)
    assert client.commands == []


def test_t3_link_reports_an_offline_device(store, client):
    from sandbox.t3_device_client import RemoteError

    _add(store, _record())

    class Offline(FakeClient):
        def run(self, *args, **kwargs):
            raise RemoteError("offline", "The device is offline.")

    with pytest.raises(TrustedDeviceError) as error:
        _client_links.t3_link(store, "a" * 32, client=Offline())
    assert error.value.status_code == 503
    assert "offline" in str(error.value)


def test_t3_link_reports_missing_t3_and_unreadable_output(store, client):
    _add(store, _record())
    client.run_result = {"output": _client_links.MISSING_T3, "exit_code": 0, "session": None}
    with pytest.raises(TrustedDeviceError) as error:
        _client_links.t3_link(store, "a" * 32, client=client)
    assert "t3" in str(error.value)

    client.run_result = {"output": "__SF_T3_LINK_BEGIN__\nnot json\n__SF_T3_LINK_END__", "exit_code": 1, "session": None}
    with pytest.raises(TrustedDeviceError) as error:
        _client_links.t3_link(store, "a" * 32, client=client)
    assert "unreadable" in str(error.value)


def test_link_url_uses_only_the_saved_origin():
    entry = _client_links._entry(
        f"{_client_links.LINK_BEGIN}\n" + json.dumps({
            "id": "link-1", "credential": "LINK-TOKEN-1234", "expiresAt": "2026-12-13T10:00:00Z",
            "pairUrl": "https://other.example.com/pair#token=LINK-TOKEN-1234",
        }) + f"\n{_client_links.LINK_END}",
        "https://studio.example.com",
    )
    assert entry["url"] == "https://studio.example.com/pair#token=LINK-TOKEN-1234"
