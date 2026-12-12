from __future__ import annotations

import pytest

from sandbox.host_config._errors import Rejected
from sandbox.trusted_devices import _host_access, _ssh, _transport
from sandbox.trusted_devices._models import DeviceRecord, TrustedDeviceError


def _device(*, addresses=None, origin="https://device.example", user="operator"):
    device = {
        "hostname": "laptop",
        "tools": {"docker": True, "dockerRunning": True, "openshell": True},
    }
    if user is not None:
        device["user"] = user
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin=origin,
        platform={"os": "Linux", "arch": "x86_64"},
        device=device,
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": origin},
        tailscale={"addresses": list(addresses or [])},
        access_state="installed",
        status="ready",
    )


def test_target_prefers_the_scanned_tailscale_ipv4():
    target = _ssh.target(_device(addresses=["fd00::1", "100.64.0.9"]))
    assert target.user == "operator"
    assert target.host == "100.64.0.9"


def test_target_accepts_a_tailscale_origin_for_devices_connected_before_the_scan():
    target = _ssh.target(_device(origin="http://100.127.104.95:3773"))
    assert target.host == "100.127.104.95"


def test_target_refuses_a_device_without_a_tailscale_address_or_user():
    with pytest.raises(TrustedDeviceError, match="Tailscale IPv4 address"):
        _ssh.target(_device(origin="https://192.168.1.4:3773"))
    with pytest.raises(TrustedDeviceError, match="operating-system user"):
        _ssh.target(_device(addresses=["100.64.0.9"], user=None))
    assert not _ssh.available(_device(origin="https://192.168.1.4:3773"))


def test_command_runs_tailscale_ssh_through_the_factory_host():
    command = _ssh.command(_device(addresses=["100.64.0.9"]), "openshell sandbox list")
    assert "ssh -T" in command
    assert "operator@100.64.0.9" in command
    assert "openshell sandbox list" in command


def test_run_turns_a_tailscale_refusal_into_a_safe_message(monkeypatch):
    def refuse(command, timeout):
        raise Rejected("Permission denied (publickey).")

    monkeypatch.setattr(_host_access, "run", refuse)
    with pytest.raises(TrustedDeviceError, match="Tailscale SSH refused"):
        _ssh.run(_device(addresses=["100.64.0.9"]), "true")


def test_run_explains_a_disabled_tailscale_ssh_listener(monkeypatch):
    def refuse(command, timeout):
        raise Rejected("ssh: connect to host 100.64.0.9 port 22: Connection refused")

    monkeypatch.setattr(_host_access, "run", refuse)
    with pytest.raises(TrustedDeviceError, match="tailscale set --ssh"):
        _ssh.run(_device(addresses=["100.64.0.9"]), "true")


def test_transport_prefers_tailscale_ssh_when_no_client_is_injected(monkeypatch):
    monkeypatch.setattr(_ssh, "available", lambda device: True)
    monkeypatch.setattr(_ssh, "run", lambda device, command, timeout: "ok")

    result = _transport.run(_device(addresses=["100.64.0.9"]), "true")

    assert result == {"output": "ok", "session": None, "transport": "tailscale-ssh"}


def test_transport_uses_an_injected_client_as_the_test_seam(monkeypatch):
    called = []

    class Client:
        def run(self, origin, identity, session, command, **kwargs):
            called.append(command)
            return {"output": "t3"}

    monkeypatch.setattr(_ssh, "available", lambda device: True)
    result = _transport.run(_device(addresses=["100.64.0.9"]), "true", client=Client())

    assert result["transport"] == "t3"
    assert called == ["true"]
