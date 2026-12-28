"""The Tailscale browser sign-in, host netmap scan, and scanned-device Connect flow."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import ClassVar

import pytest
from sandbox.host_config import _factory_host
from sandbox.trusted_devices import (
    _host_access,
    _service,
    _state,
    _tailnet,
    _tailscale_host,
    _tailscale_service,
    _tailscale_state,
)
from sandbox.trusted_devices._models import DeviceRecord, DeviceState, TrustedDeviceError
from sandbox.trusted_devices._tailscale_models import TailscaleHost, TailscalePeer

from .conftest import FakeClient, FakeConnection

pytestmark = pytest.mark.slow_sandbox

DEVICE_ID = "n123"
TAILNET_IP = "100.64.0.9"
PAIRING = f"http://{TAILNET_IP}:3773/pair#token=once"
AUTH_URL = "https://login.tailscale.com/a/0123456789abcdef"


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def connected_host(**overrides) -> TailscaleHost:
    value = TailscaleHost(
        installed=True, connected=True, id="n-host", hostname="factory", os="linux",
        dns_name="factory.tail.ts.net", addresses=["100.64.0.5"], version="1.80.0",
        tailnet="tail.ts.net", tags=["tag:factory-host"], checked_at=_now(),
    )
    return value.model_copy(update=overrides)


def direct_peer(**overrides) -> TailscalePeer:
    value = TailscalePeer(
        id=DEVICE_ID, hostname="studio", dns_name="studio.tail.ts.net", os="linux",
        addresses=[TAILNET_IP], tags=["tag:laptop"], user="owner@example.com",
        online=True, direct=True, relay=None, last_seen=None,
    )
    return value.model_copy(update=overrides)


@pytest.fixture
def tailscale(store, monkeypatch):
    """A connected Factory Host whose netmap contains the studio."""
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (connected_host(), [direct_peer()]))
    _tailscale_service.check_host(store)
    return store


def _add_installed_record(store, *, device_id: str = DEVICE_ID) -> str:
    row = DeviceRecord(
        id="a" * 32,
        name="studio",
        environment_id="env-1",
        origin=f"http://{TAILNET_IP}:3773",
        tailscale={"device_id": device_id, "name": "studio", "addresses": [TAILNET_IP]},
        access_state="installed",
        status="ready",
    )

    def add(state: DeviceState) -> DeviceState:
        state.devices = [row]
        return state

    _state.modify(store, add)
    return row.id


def test_view_has_no_retired_oauth_client_fields(store):
    result = _tailscale_service.view(store)
    assert result["host"]["installed"] is False
    assert result["host"]["auth_url"] is None
    assert result["scanned_at"] is None
    assert "credentials" not in result


def test_legacy_oauth_client_secret_is_removed_on_view(store):
    legacy = _tailscale_state._LegacyState(credentials={"client_secret": "tskey-old-secret"})
    with store._tx() as conn:
        store._db_put_singleton(conn, _tailscale_state.KEY, legacy)
    _tailscale_service.view(store)
    with store._tx(read_only=True) as conn:
        raw = conn.execute(
            "SELECT data_json FROM singletons WHERE name = ?", (_tailscale_state.KEY,)
        ).fetchone()[0]
    assert "credentials" not in raw
    assert "tskey-old-secret" not in raw


def test_login_host_returns_the_browser_sign_in_url(store, monkeypatch):
    calls: list[tuple[str, str | None]] = []
    pending = connected_host(connected=False, backend_state="NeedsLogin", auth_url=AUTH_URL,
                             error="The Factory Host is not signed in to Tailscale.")

    def login(name: str, tag: str | None):
        calls.append((name, tag))
        return pending, [direct_peer()]

    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (TailscaleHost(installed=True), []))
    monkeypatch.setattr(_tailscale_host, "login", login)
    result = _tailscale_service.login_host(store, "factory", "tag:factory-host")
    assert calls == [("factory", "tag:factory-host")]
    assert result["host"]["auth_url"] == AUTH_URL
    assert result["host"]["connected"] is False
    assert _tailscale_service.view(store)["host"]["auth_url"] == AUTH_URL


def test_login_host_rejects_an_invalid_tailnet_tag(store, monkeypatch):
    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.login_host(store, "factory", "factory-host")
    assert "tag:factory-host" in str(error.value)


def test_login_host_requires_tailscale_to_be_installed(store, monkeypatch):
    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (TailscaleHost(installed=False), []))
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.login_host(store, "factory", "")
    assert "Install Tailscale" in str(error.value)


def test_login_command_starts_browser_signin_without_an_auth_key(monkeypatch):
    calls: list[dict] = []

    def run(command, *, timeout=20, stdin=None):
        calls.append({"command": command, "timeout": timeout, "stdin": stdin})
        return json.dumps({
            "Version": "1.80.0",
            "BackendState": "NeedsLogin",
            "AuthURL": AUTH_URL,
            "Self": {"ID": "n-host", "HostName": "factory", "DNSName": "factory.tail.ts.net.",
                     "TailscaleIPs": ["100.64.0.5"], "Tags": ["tag:factory-host"]},
            "CurrentTailnet": {"Name": "tail.ts.net"},
        })

    monkeypatch.setattr(_host_access, "run", run)
    host, peers = _tailscale_host.login("factory-node", "tag:factory-host")
    command = calls[0]["command"]
    assert calls[0]["stdin"] is None
    assert "--auth-key" not in command
    assert "--hostname=factory-node" in command
    assert "--advertise-tags=tag:factory-host" in command
    assert "--timeout=12s" in command
    assert host.auth_url == AUTH_URL
    assert host.tags == ["tag:factory-host"]
    assert peers == []


def test_install_uses_the_official_script_and_checks_curl_first(monkeypatch):
    calls: list[dict] = []

    def run(command, *, timeout=20, stdin=None):
        calls.append({"command": command, "timeout": timeout, "stdin": stdin})
        return ""

    monkeypatch.setattr(_host_access, "run", run)
    _tailscale_host.install()
    assert "curl -fsSL" in calls[0]["command"]
    assert "https://tailscale.com/install.sh" in calls[0]["command"]
    assert "| $SUDO sh" not in calls[0]["command"]


def test_join_host_keeps_the_auth_key_out_of_the_shell_command(monkeypatch):
    calls: list[dict] = []

    def run(command, *, timeout=20, stdin=None):
        calls.append({"command": command, "timeout": timeout, "stdin": stdin})
        return ""

    monkeypatch.setattr(_host_access, "run", run)
    _tailscale_host.up("tskey-auth-one", "factory-node")
    assert calls[0]["stdin"] == "tskey-auth-one"
    assert "tskey-auth-one" not in calls[0]["command"]
    assert "--auth-key=file:" in calls[0]["command"]
    assert "--hostname=factory-node" in calls[0]["command"]


def test_join_host_validates_and_reports_an_offline_host(store, monkeypatch):
    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    with pytest.raises(TrustedDeviceError):
        _tailscale_service.join_host(store, "not-a-key")

    disconnected = TailscaleHost(installed=True, connected=False, error="The Factory Host is not signed in to Tailscale.")
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (disconnected, []))
    monkeypatch.setattr(_tailscale_host, "up", lambda key, name: "")
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.join_host(store, "tskey-auth-one")
    assert "not signed in" in str(error.value)


def test_host_install_requires_the_saved_factory_host_and_reports_the_joined_node(store, monkeypatch):
    monkeypatch.setattr(_factory_host, "load", lambda: None)
    with pytest.raises(TrustedDeviceError):
        _tailscale_service.install_host(store)

    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    installed: list[bool] = []
    monkeypatch.setattr(_tailscale_host, "install", lambda: installed.append(True) or "installed")
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (connected_host(), []))
    result = _tailscale_service.install_host(store)
    assert installed == [True]
    assert result["host"]["installed"] is True
    assert result["host"]["connected"] is True


def test_scan_marks_connected_ready_and_offline_peers(store, monkeypatch):
    _add_installed_record(store)
    peers = [
        direct_peer(),
        direct_peer(id="n456", hostname="desk", dns_name="desk.tail.ts.net",
                    addresses=["100.64.0.10"], direct=False, relay="fra"),
        direct_peer(id="n789", hostname="old", dns_name="old.tail.ts.net",
                    addresses=["100.64.0.11"], online=False, last_seen="2026-12-01T00:00:00Z"),
        direct_peer(id="n999", hostname="expired", dns_name="expired.tail.ts.net",
                    addresses=["100.64.0.12"], online=True, expired=True),
    ]
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (connected_host(), peers))
    result = _tailscale_service.scan(store)
    rows = {row["id"]: row for row in result["devices"]}
    assert rows[DEVICE_ID]["status"] == "connected"
    assert rows[DEVICE_ID]["trusted_device_id"] == "a" * 32
    assert rows[DEVICE_ID]["route"] == "direct"
    assert rows[DEVICE_ID]["user"] == "owner@example.com"
    assert rows["n456"]["status"] == "ready"
    assert rows["n456"]["route"] == "relay"
    assert rows["n456"]["relay"] == "fra"
    assert rows["n789"]["status"] == "offline"
    assert rows["n999"]["status"] == "offline"
    assert rows["n999"]["expired"] is True
    assert rows["n-host"]["is_factory_host"] is True
    assert result["host"]["connected"] is True


def test_scan_links_a_legacy_api_device_record_by_its_saved_name(store, monkeypatch):
    row = DeviceRecord(
        id="b" * 32,
        name="studio",
        environment_id="env-1",
        origin="https://studio.example.com",
        tailscale={"device_id": "n-old-api-id", "name": "studio", "addresses": []},
        access_state="installed",
        status="ready",
    )

    def add(state: DeviceState) -> DeviceState:
        state.devices = [row]
        return state

    _state.modify(store, add)
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (connected_host(), [direct_peer()]))
    result = _tailscale_service.scan(store)
    studio = next(item for item in result["devices"] if item["id"] == DEVICE_ID)
    assert studio["trusted_device_id"] == row.id


def test_scan_refuses_when_the_factory_host_is_not_connected(store, monkeypatch):
    monkeypatch.setattr(
        _tailscale_host, "read_status",
        lambda: (TailscaleHost(installed=True, connected=False, error="The Factory Host is not signed in."), []),
    )
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.scan(store)
    assert "Join the Factory Host" in str(error.value)


def test_parse_status_reads_auth_url_tags_user_and_expiry():
    payload = {
        "Version": "1.80.0",
        "BackendState": "NeedsLogin",
        "AuthURL": AUTH_URL,
        "Self": {
            "ID": "n-host", "HostName": "factory", "DNSName": "factory.tail.ts.net.",
            "OS": "linux", "TailscaleIPs": ["100.64.0.5"],
            "Tags": ["tag:factory-host"], "KeyExpiry": "2027-06-10T00:00:00Z",
        },
        "CurrentTailnet": {"Name": "tail.ts.net"},
        "User": {"1": {"LoginName": "owner@example.com"}},
        "Peer": {
            "key": {
                "ID": "n123", "HostName": "studio", "DNSName": "studio.tail.ts.net.", "OS": "linux",
                "TailscaleIPs": ["100.64.0.9"], "Tags": ["tag:laptop"], "UserID": 1,
                "Online": True, "CurAddr": "203.0.113.9:41641", "Relay": "fra",
                "KeyExpiry": "2027-06-10T00:00:00Z", "Expired": False,
            }
        },
    }
    host, peers = _tailscale_host.parse_status(json.dumps(payload))
    assert host.connected is False
    assert host.backend_state == "NeedsLogin"
    assert host.auth_url == AUTH_URL
    assert host.tags == ["tag:factory-host"]
    assert host.key_expiry == "2027-06-10T00:00:00Z"
    assert peers[0].direct is True
    assert peers[0].relay == "fra"
    assert peers[0].user == "owner@example.com"
    assert peers[0].tags == ["tag:laptop"]
    assert peers[0].key_expiry == "2027-06-10T00:00:00Z"

    payload["AuthURL"] = "https://evil.example.com/a/abc123"
    host, _ = _tailscale_host.parse_status(json.dumps(payload))
    assert host.auth_url is None

    host, peers = _tailscale_host.parse_status(_tailscale_host.MISSING)
    assert host.installed is False and peers == []
    host, peers = _tailscale_host.parse_status(f"{_tailscale_host.ERROR}\nsudo: a password is required")
    assert host.installed is True
    assert "sudo" in host.error


def test_pairing_url_must_name_the_scanned_device_before_factory_contacts_it(store, tailscale, monkeypatch):
    monkeypatch.setattr(_host_access, "route_interface", lambda address: "tailscale0")
    client = FakeClient()
    client.probe_result["session"]["httpBaseUrl"] = f"http://{TAILNET_IP}:3773"
    client.probe_result["session"]["wsBaseUrl"] = f"ws://{TAILNET_IP}:3773"
    with pytest.raises(TrustedDeviceError) as error:
        _service.probe(store, "http://100.64.0.10:3773/pair#token=once", tailscale_device_id=DEVICE_ID, client=client)
    assert TAILNET_IP in str(error.value)
    assert client.probed == []

    result = _service.probe(store, PAIRING, tailscale_device_id=DEVICE_ID, client=client)
    assert result["device"]["tailscale"]["device_id"] == DEVICE_ID
    assert client.probed == [(PAIRING, f"http://{TAILNET_IP}:3773")]


def test_connectable_peer_requires_an_online_scanned_device(store, tailscale, monkeypatch):
    assert _tailscale_service.connectable_peer(store, DEVICE_ID).id == DEVICE_ID
    monkeypatch.setattr(_tailscale_host, "read_status", lambda: (connected_host(), [direct_peer(online=False)]))
    _tailscale_service.check_host(store)
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.connectable_peer(store, DEVICE_ID)
    assert "offline" in str(error.value)
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.connectable_peer(store, "n-host")
    assert "Factory Host" in str(error.value)


def test_linked_device_matches_a_connected_peer(store, tailscale):
    assert _tailscale_service.linked_device(store, direct_peer()) is None
    _add_installed_record(store)
    linked = _tailscale_service.linked_device(store, direct_peer())
    assert linked is not None
    assert linked.id == "a" * 32


def test_a_second_connect_for_the_same_tailscale_device_is_refused(store, tailscale, monkeypatch):
    monkeypatch.setattr(_host_access, "route_interface", lambda address: "tailscale0")
    client = FakeClient()
    client.probe_result["session"]["httpBaseUrl"] = f"http://{TAILNET_IP}:3773"
    client.probe_result["session"]["wsBaseUrl"] = f"ws://{TAILNET_IP}:3773"
    _service.probe(store, PAIRING, tailscale_device_id=DEVICE_ID, client=client)
    _add_installed_record(store)
    with pytest.raises(TrustedDeviceError) as error:
        _service.probe(store, PAIRING, tailscale_device_id=DEVICE_ID, client=client)
    assert "already connected" in str(error.value)


def test_a_manually_added_device_cannot_be_connected_again_through_its_tailnet_entry(store, tailscale, monkeypatch):
    monkeypatch.setattr(_host_access, "route_interface", lambda address: "tailscale0")
    client = FakeClient()
    client.probe_result["session"]["httpBaseUrl"] = f"http://{TAILNET_IP}:3773"
    client.probe_result["session"]["wsBaseUrl"] = f"ws://{TAILNET_IP}:3773"
    _service.probe(store, PAIRING, client=client)
    with pytest.raises(TrustedDeviceError) as error:
        _service.probe(store, PAIRING, tailscale_device_id=DEVICE_ID, client=client)
    assert "already connected" in str(error.value)


def test_the_factory_host_itself_cannot_be_connected(store, tailscale):
    with pytest.raises(TrustedDeviceError) as error:
        _tailscale_service.verify_pairing_device(store, "n-host", "http://100.64.0.5:3773/pair#token=once")
    assert "This is the Factory Host" in str(error.value)


class FakeResponse:
    def __init__(self, status: int = 200) -> None:
        self.status_code = status

    def json(self):
        return {"environmentId": "env-1", "serverVersion": "0.1.15"}


class FakeHTTP:
    response = FakeResponse()
    urls: ClassVar[list[str]] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False

    def get(self, url: str):
        self.urls.append(url)
        return self.response


def test_connection_check_measures_the_backend_path_and_reports_the_route(store, tailscale, monkeypatch):
    row = DeviceRecord(
        id="a" * 32, name="studio", environment_id="env-1", origin=f"http://{TAILNET_IP}:3773",
        tailscale={"device_id": DEVICE_ID, "name": "studio", "addresses": [TAILNET_IP]},
    )
    monkeypatch.setattr(_tailnet, "verified_origin", lambda origin: origin)
    monkeypatch.setattr(_tailscale_service.httpx, "Client", FakeHTTP)
    result = _tailscale_service.check_connection(store, row)
    assert result is not None
    assert result["reachable"] is True
    assert result["route"] == "direct"
    assert result["environment_id"] == "env-1"
    assert isinstance(result["latency_ms"], int)

    FakeHTTP.response = FakeResponse(503)
    result = _tailscale_service.check_connection(store, row)
    assert result is not None
    assert result["reachable"] is False
    assert "HTTP 503" in result["error"]
    FakeHTTP.response = FakeResponse()
