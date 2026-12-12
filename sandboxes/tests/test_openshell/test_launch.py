from __future__ import annotations

from unittest.mock import patch

import pytest

from sandbox.core import LaunchRequest, validate_launch_request
from sandbox.openshell._launch import OpenShellError, launch
from sandbox.trusted_devices._models import DeviceRecord, DeviceState


class FakeStore:
    def __init__(self, device: DeviceRecord):
        self.device = device


def _device(*, docker=True, openshell=True, arch="x86_64") -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": arch},
        device={"hostname": "laptop", "tools": {"docker": docker, "dockerRunning": docker, "openshell": openshell}},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


class FakeClient:
    def __init__(self):
        self.commands: list[str] = []

    def run(self, origin, identity, session, command, **kwargs):
        self.commands.append(command)
        if "__SF_OPENSHELL_CREATE_BEGIN__" in command:
            return {"output": (
                "build log\n__SF_OPENSHELL_CREATE_BEGIN__\n"
                '{"name":"box-1234","service_urls":{"":"https://sandbox.example"}}\n'
                "__SF_OPENSHELL_CREATE_END__\n"
            )}
        return {"output": (
            "__SF_OPENSHELL_PAIR_BEGIN__\n"
            '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
            "__SF_OPENSHELL_PAIR_END__\n"
        )}


def _request(**kwargs) -> LaunchRequest:
    return LaunchRequest(backend="openshell", backend_device="device-1", name="box", **kwargs)


def test_launch_builds_the_manifest_image_and_returns_the_t3_pairing_url():
    store = FakeStore(_device())
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch._bundle.public_origin", return_value="https://factory.example"),
        patch("sandbox.openshell._launch.build_context", return_value=b"context"),
        patch("sandbox.openshell._launch.manifest_digest", return_value="abc123"),
        patch("sandbox.openshell._launch._tokens.issue", return_value="build-token"),
        patch("sandbox.openshell._launch._tailnet.verified_origin", return_value=None),
    ):
        running = launch(_request(repo="sFactory0/software-factory"), store=store, client=client)

    assert running.response.backend == "openshell"
    assert running.response.device_name == "operator-laptop"
    assert running.response.sandbox_id.startswith("openshell-device-1-")
    assert running.response.t3_url == "https://sandbox.example"
    assert running.response.t3_pair_url.endswith("#token=pair-token")
    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "docker build" in create
    assert "--expose 3775" in create
    assert "--policy" in create and "openshell-policy.yaml" in create
    assert "--env" in create
    assert "WORKSTATION_KIND=openshell-sandbox" in create
    assert "openshell sandbox delete" not in create


def test_launch_refuses_a_device_without_openshell_readiness():
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device(docker=False)])),
    ):
        with pytest.raises(OpenShellError, match="Docker"):
            launch(_request(), store=FakeStore(_device(docker=False)), client=FakeClient())


def test_launch_refuses_arm64_and_snapshots():
    with patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device(arch="aarch64")])):
        with pytest.raises(OpenShellError, match="x86_64"):
            launch(_request(), store=FakeStore(_device(arch="aarch64")), client=FakeClient())
    with pytest.raises(OpenShellError, match="snapshot"):
        launch(_request(from_snapshot="im-1"), store=FakeStore(_device()), client=FakeClient())


def test_launch_request_rejects_modal_only_options_for_openshell():
    validate_launch_request(_request())
    for kwargs in ({"vm": True}, {"xfce": True}, {"memory": 2}, {"react_native": True}, {"sops": True}, {"profile": "work"}):
        with pytest.raises(ValueError, match="does not support"):
            validate_launch_request(_request(**kwargs))
    with pytest.raises(ValueError, match="requires"):
        validate_launch_request(LaunchRequest(backend="openshell"))
    with pytest.raises(ValueError, match="only be used"):
        validate_launch_request(LaunchRequest(backend="modal", backend_device="device-1"))


def test_a_local_gateway_service_is_forwarded_over_the_device_tailnet():
    from sandbox.openshell._launch import _forward

    assert _forward("noise\n__SF_OPENSHELL_FORWARD__ 18001 http://100.64.0.5:18001\n") == (
        18001, "http://100.64.0.5:18001",
    )
