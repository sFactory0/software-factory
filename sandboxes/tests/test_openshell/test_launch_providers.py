"""An OpenShell launch carries the Provider Plan and stages leased credentials before T3 starts."""

from __future__ import annotations

import base64
import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox.core import LaunchRequest
from sandbox.openshell._image import published_tag
from sandbox.openshell._launch import launch, terminate
from sandbox.trusted_devices._models import DeviceRecord, DeviceState

DIGEST = "sha256:" + "a" * 64
PAIR = (
    "__SF_OPENSHELL_PAIR_BEGIN__\n"
    '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
    "__SF_OPENSHELL_PAIR_END__\n"
)


def _device() -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": "x86_64"},
        device={"hostname": "laptop", "tools": {"docker": True, "dockerRunning": True, "openshell": True, "tailscaleSsh": True}},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


class FakeStore:
    def __init__(self, device: DeviceRecord):
        self.device = device


class FakeClient:
    def __init__(self):
        self.commands: list[str] = []
        self.stdins: list[str | None] = []

    def run(self, origin, identity, session, command, **kwargs):
        self.commands.append(command)
        self.stdins.append(kwargs.get("stdin"))
        if "__SF_OPENSHELL_CREATE_BEGIN__" in command:
            name = re.search(r"openshell sandbox create --name (\S+)", command).group(1)
            return {"output": (
                "build log\n__SF_OPENSHELL_CREATE_BEGIN__\n"
                + json.dumps({"name": name, "service_urls": {"": "https://sandbox.example"}})
                + "\n__SF_OPENSHELL_CREATE_END__\n"
            )}
        if "__SF_OPENSHELL_PAIR_BEGIN__" in command:
            return {"output": PAIR}
        return {"output": ""}


def _request() -> LaunchRequest:
    return LaunchRequest(backend="openshell", backend_device="device-1", name="box")


def _lease():
    return SimpleNamespace(
        provider="codex",
        sign_in_id="sign-in-1",
        sign_in_name="Work",
        files={"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'},
    )


def _launch(monkeypatch, client: FakeClient, lease):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    monkeypatch.setattr(
        "sandbox.openshell._launch._provider_environment",
        lambda *args, **kwargs: {"OPENCODE_GO_API_KEY": "opencode-key", "ANTIGRAVITY_TOKENS": "[]"},
    )
    monkeypatch.setattr("sandbox.openshell._launch._providers.claim_host_signins", lambda *args, **kwargs: [lease])
    monkeypatch.setattr(
        "sandbox.openshell._launch._providers._opencode_files",
        lambda *args, **kwargs: (
            {".config/opencode/opencode.json": base64.b64encode(b'{"provider":{}}').decode()},
            {"defaultThreadEnvMode": "worktree"},
        ),
    )
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch.published_tag", wraps=published_tag),
    ):
        return launch(_request(), store=FakeStore(_device()), client=client)


def test_launch_carries_the_provider_plan_and_stages_leased_credentials(monkeypatch):
    client = FakeClient()
    lease = _lease()

    running = _launch(monkeypatch, client, lease)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "OPENCODE_GO_API_KEY=opencode-key" in create
    assert "ANTIGRAVITY_TOKENS=[]" in create
    assert "CODEX_HOME=/sandbox/.codex-profile" in create
    assert "CLAUDE_CONFIG_DIR=/sandbox/.claude-profile" in create
    assert "CODEX_RUNTIME_INSTALLED=1" in create
    assert "CLAUDE_RUNTIME_INSTALLED=1" in create
    assert "FACTORY_PROVIDER_STAGE=1" in create
    match = re.search(r"FACTORY_PROVIDER_PLAN_B64=(\S+)", create)
    assert match is not None
    plan = json.loads(base64.b64decode(match.group(1)))
    assert plan["providers"]["codex"]["setup"] == "existing"
    assert plan["providers"]["claude"]["setup"] == "managed"
    assert "files" not in plan

    credential = next(command for command in client.commands if "/.codex-profile/auth.json" in command)
    assert "base64 -d" in credential
    assert any("factory-providers-ready" in command for command in client.commands)
    assert running.response.providers == {
        "antigravity": "manual",
        "opencode": "host-key",
        "codex": "host-sign-in",
        "claude": "manual",
    }
    assert running.response.provider_leases == [
        {"provider": "codex", "sign_in_id": "sign-in-1", "name": "Work"}
    ]


def test_a_failed_launch_releases_the_provider_lease(monkeypatch):
    released: list[bool] = []
    lease = _lease()
    lease.release = lambda: released.append(True)
    client = FakeClient()

    def fail(*args, **kwargs):
        raise RuntimeError("device command failed")

    client.run = fail
    with pytest.raises(Exception):
        _launch(monkeypatch, client, lease)

    assert released == [True]


def test_termination_reattaches_and_saves_provider_credentials(monkeypatch):
    saved: list[tuple[str, str]] = []
    record = SimpleNamespace(
        sandbox_id="openshell-device-1-box-1",
        sandbox_name="box-1",
        device_id="device-1",
        device_port=None,
        provider_leases=[{"provider": "codex", "sign_in_id": "sign-in-1", "name": "Work"}],
    )
    lease = _lease()
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: _device())
    monkeypatch.setattr(
        "sandbox.openshell._launch._providers.host_signin_service",
        lambda store: SimpleNamespace(claim=lambda sign_in_id, owner, ttl: lease),
    )
    monkeypatch.setattr(
        "sandbox.openshell._launch._providers.save_signins",
        lambda device, name, leases, client=None, release=True, log=None: saved.append((name, leases[0].sign_in_id)) or {"saved": ["codex"], "held": []},
    )
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "deleted")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)

    result = terminate(record, store=FakeStore(_device()))

    assert saved == [("box-1", "sign-in-1")]
    assert result["providers"] == {"saved": ["codex"], "held": []}
    assert result["terminated"] is True
