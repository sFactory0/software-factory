"""Plain-HTTP device origins need a verified Tailscale route (ADR 0186, amendment)."""

from __future__ import annotations

import pytest

from sandbox.host_config import _factory_host
from sandbox.host_config._errors import Rejected, Unavailable
from sandbox.trusted_devices import _host_access, _service, _tailnet
from sandbox.trusted_devices._models import TrustedDeviceError

from .conftest import FakeClient, FakeConnection

pytestmark = pytest.mark.slow_sandbox

TAILNET = "http://100.100.100.100:3773"
PAIRING = f"{TAILNET}/pair#token=once"


@pytest.fixture
def route(monkeypatch):
    """The Factory Host's answer for each address the backend asks it to route."""
    answers = {"interface": "tailscale0", "asked": []}

    def route_interface(address):
        answers["asked"].append(address)
        if isinstance(answers["interface"], Exception):
            raise answers["interface"]
        return answers["interface"]

    monkeypatch.setattr(_host_access, "route_interface", route_interface)
    return answers


def _tailnet_client() -> FakeClient:
    client = FakeClient()
    client.probe_result["session"]["httpBaseUrl"] = TAILNET
    client.probe_result["session"]["wsBaseUrl"] = "ws://100.100.100.100:3773"
    return client


def _device(store, device_id: str) -> dict:
    return next(row for row in _service.list_devices(store)["devices"] if row["id"] == device_id)


@pytest.mark.parametrize(
    ("pairing_url", "origin"),
    [
        ("http://100.100.100.100:3773/pair#token=t", "http://100.100.100.100:3773"),
        ("https://studio.example.com/pair#token=t", "https://studio.example.com"),
        ("https://app.t3.codes/pair?host=http%3A%2F%2F100.100.100.100%3A3773&token=t", "http://100.100.100.100:3773"),
        ("http://100.100.100.100:80/pair#token=t", "http://100.100.100.100"),
        ("ftp://studio.example.com/pair#token=t", None),
        ("http://user:secret@100.100.100.100:3773/pair#token=t", None),
        ("http://100.100.100.100:notaport/pair#token=t", None),
    ],
)
def test_pairing_origin_names_the_target_the_way_t3_code_does(pairing_url, origin):
    assert _tailnet.pairing_origin(pairing_url) == origin


def test_https_origins_need_no_tailscale_check(route):
    assert _tailnet.verified_origin("https://studio.example.com") is None
    assert _tailnet.verified_origin(None) is None
    assert route["asked"] == []


@pytest.mark.parametrize(
    "origin",
    ["http://192.168.1.20:3773", "http://100.63.255.255:3773", "http://100.128.0.1:3773", "http://studio.example.com:3773"],
)
def test_plain_http_outside_the_tailscale_range_is_refused_without_a_route_check(route, origin):
    with pytest.raises(TrustedDeviceError) as error:
        _tailnet.verified_origin(origin)
    assert error.value.status_code == 422
    assert error.value.code == "transport"
    assert route["asked"] == []


@pytest.mark.parametrize(("origin", "address"), [("http://100.64.0.1:3773", "100.64.0.1"), ("http://100.127.255.254:3773", "100.127.255.254")])
def test_plain_http_inside_the_tailscale_range_is_checked_on_the_factory_host(route, origin, address):
    assert _tailnet.verified_origin(origin) == origin
    assert route["asked"] == [address]


@pytest.mark.parametrize("interface", ["eth0", None])
def test_a_route_outside_tailscale_names_the_interface_it_uses(route, interface):
    route["interface"] = interface
    with pytest.raises(TrustedDeviceError) as error:
        _tailnet.verified_origin(TAILNET)
    assert error.value.status_code == 503
    assert error.value.code == "offline"
    assert "not Tailscale" in str(error.value)
    assert (interface or "no network route") in str(error.value)


@pytest.mark.parametrize("failure", [Unavailable("No SSH answer"), Rejected("SSH failed")])
def test_an_unanswered_factory_host_check_asks_for_the_connection(route, failure):
    route["interface"] = failure
    with pytest.raises(TrustedDeviceError) as error:
        _tailnet.verified_origin(TAILNET)
    assert error.value.code == "offline"
    assert "Verify the Factory Host connection" in str(error.value)


@pytest.mark.parametrize(
    ("output", "interface"),
    [
        ("100.64.0.9 dev tailscale0 table 52 src 100.64.0.5 uid 0 \\    cache\n", "tailscale0"),
        ("100.100.100.100 via 10.0.0.1 dev eth0 src 10.0.0.5 uid 0 \\    cache\n", "eth0"),
        ("", None),
    ],
)
def test_route_output_names_the_interface_the_kernel_uses(output, interface):
    assert _host_access.parse_route_interface(output) == interface


def test_route_lookup_refuses_a_non_ipv4_address_before_running_ssh(monkeypatch):
    commands: list[str] = []
    monkeypatch.setattr(_factory_host, "load", lambda: FakeConnection())
    monkeypatch.setattr(_host_access, "_run", lambda connection, command, **_: commands.append(command) or "")
    with pytest.raises(ValueError):
        _host_access.route_interface("100.64.0.1; rm -rf /")
    assert commands == []


def test_plain_http_pairing_contacts_the_device_once_the_tailscale_route_is_verified(store, factory, route):
    client = _tailnet_client()
    result = _service.probe(store, PAIRING, client=client)
    assert result["device"]["status"] == "pending"
    assert client.probed == [(PAIRING, TAILNET)]
    assert route["asked"] == ["100.100.100.100"]


def test_unverified_plain_http_pairing_never_reaches_the_device(store, route):
    route["interface"] = "eth0"
    client = FakeClient()
    with pytest.raises(TrustedDeviceError) as error:
        _service.probe(store, PAIRING, client=client)
    assert error.value.status_code == 503
    assert "not Tailscale" in str(error.value)
    assert client.probed == []


def test_plain_http_to_a_domain_name_is_refused_before_any_route_or_device_contact(store, route):
    client = FakeClient()
    with pytest.raises(TrustedDeviceError) as error:
        _service.probe(store, "http://studio.example.com:3773/pair#token=once", client=client)
    assert error.value.status_code == 422
    assert route["asked"] == []
    assert client.probed == []


def test_device_actions_recheck_the_route_and_leave_an_unreachable_device_visible(store, factory, route):
    client = _tailnet_client()
    device_id = _service.probe(store, PAIRING, client=client)["device"]["id"]
    _service.install(store, device_id, client=client)
    assert client.run_origins == [(TAILNET, TAILNET)]

    route["interface"] = "eth0"
    with pytest.raises(TrustedDeviceError) as error:
        _service.test(store, device_id, client=client)
    assert error.value.code == "offline"
    assert len(client.run_origins) == 1, "a failed route check must not contact the device"
    device = _device(store, device_id)
    assert device["status"] == "offline"
    assert "not Tailscale" in device["error"]

    route["interface"] = "tailscale0"
    _service.test(store, device_id, client=client)
    assert client.run_origins[-1] == (TAILNET, TAILNET)


def test_install_refuses_an_unverified_plain_http_device_and_keeps_it_pending(store, factory, route):
    client = _tailnet_client()
    device_id = _service.probe(store, PAIRING, client=client)["device"]["id"]
    route["interface"] = "eth0"
    with pytest.raises(TrustedDeviceError):
        _service.install(store, device_id, client=client)
    assert client.run_origins == []
    assert _device(store, device_id)["status"] == "pending"


def test_removal_revokes_the_host_key_but_keeps_an_unreachable_device_visible(store, factory, route):
    client = _tailnet_client()
    device_id = _service.probe(store, PAIRING, client=client)["device"]["id"]
    _service.install(store, device_id, client=client)

    route["interface"] = "eth0"
    with pytest.raises(TrustedDeviceError) as error:
        _service.remove(store, device_id, client=client)
    assert error.value.status_code == 503
    assert factory["removed"] == [device_id]
    assert len(client.run_origins) == 1, "the device's files are cleaned up only through the verified route"
    device = _device(store, device_id)
    assert device["access_state"] == "removing"
    assert device["status"] == "offline"
    assert "not Tailscale" in device["error"]
