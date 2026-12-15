"""An OpenShell launch leases Sign-ins, stages the exclusive ones, and settles every lease on its way out."""

from __future__ import annotations

import base64
import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox import _launcher_secrets
from sandbox.core import LaunchRequest
from sandbox.openshell._image import published_tag
from sandbox.openshell._launch import launch, terminate
from sandbox.openshell._errors import OpenShellError
from sandbox.sign_in_consumers import live_leases
from sandbox.trusted_devices._models import DeviceRecord, DeviceState

DIGEST = "sha256:" + "a" * 64
PAIR = (
    "__SF_OPENSHELL_PAIR_BEGIN__\n"
    '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
    "__SF_OPENSHELL_PAIR_END__\n"
)
ROTATED = b'{"tokens":{"access_token":"rotated-access","refresh_token":"rotated-refresh"}}'
CONSUMER = "openshell_sandbox"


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


class FakeClient:
    """Scripted device: creates the sandbox, reports the rotated credential on read, and can fail one step."""

    def __init__(self, *, fail_at: str | None = None):
        self.commands: list[str] = []
        self.stdins: list[str | None] = []
        self.fail_at = fail_at

    def run(self, origin, identity, session, command, **kwargs):
        self.commands.append(command)
        self.stdins.append(kwargs.get("stdin"))
        if self.fail_at and self.fail_at in command:
            raise RuntimeError("device command failed")
        if "__SF_OPENSHELL_CREATE_BEGIN__" in command:
            name = re.search(r"openshell sandbox create --name (\S+)", command).group(1)
            return {"output": (
                "build log\n__SF_OPENSHELL_CREATE_BEGIN__\n"
                + json.dumps({"name": name, "service_urls": {"": "https://sandbox.example"}})
                + "\n__SF_OPENSHELL_CREATE_END__\n"
            )}
        if "__SF_OPENSHELL_PAIR_BEGIN__" in command:
            return {"output": PAIR}
        if "base64 -w0" in command:
            return {"output": base64.b64encode(ROTATED).decode()}
        return {"output": ""}


class _Store:
    def __init__(self, database: str):
        self.database = database


def _request(**extra) -> LaunchRequest:
    class Request(LaunchRequest):
        sign_ins: dict[str, str] | None = None

    return Request(backend="openshell", backend_device="device-1", name="box", **extra)


def _launch(monkeypatch, client: FakeClient, store, *, request=None):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    monkeypatch.setattr(
        "sandbox.openshell._launch._provider_environment",
        lambda *args, **kwargs: {"EXA_API_KEY": "exa"},
    )
    monkeypatch.setattr(
        _launcher_secrets, "provider_env_from_leases",
        lambda leases: {"OPENCODE_GO_API_KEY": "store-opencode-key"}, raising=False,
    )
    monkeypatch.setattr(
        "sandbox.openshell._launch._providers._provider_plan_files",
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
        return launch(request or _request(), store=store, client=client)


def _live(signs, sandbox_id: str):
    return {lease.provider: state for state, lease in live_leases(signs, consumer_kind=CONSUMER, external_ref=sandbox_id)}


def test_launch_stages_the_leased_credentials_and_reports_each_provider(monkeypatch, signs, add_signed_in, tmp_path):
    codex = add_signed_in("codex")
    add_signed_in("opencode", identity=None)
    client = FakeClient()

    running = _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")))

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "OPENCODE_GO_API_KEY=store-opencode-key" in create
    assert "EXA_API_KEY=exa" in create
    assert "ANTIGRAVITY_TOKENS" not in create
    assert "CODEX_HOME=/sandbox/.codex-profile" in create
    assert "FACTORY_PROVIDER_STAGE=1" in create
    plan = json.loads(base64.b64decode(re.search(r"FACTORY_PROVIDER_PLAN_B64=(\S+)", create).group(1)))
    assert plan["providers"]["codex"]["setup"] == "existing"
    assert plan["providers"]["claude"]["setup"] == "managed"
    assert "files" not in plan
    assert any("/.codex-profile/auth.json" in command and "base64 -d" in command for command in client.commands)
    assert any("factory-providers-ready" in command for command in client.commands)
    assert running.response.providers == {
        "antigravity": "manual", "opencode": "host-key", "codex": "host-sign-in", "claude": "manual",
    }
    by_provider = {row["provider"]: row for row in running.response.sign_ins}
    assert by_provider["codex"] == {"provider": "codex", "sign_in_id": codex, "name": "Sign-in 1", "reason": None}
    assert by_provider["claude"]["reason"] == "none_configured"
    assert set(_live(signs, running.response.sandbox_id)) == {"codex", "opencode"}


def test_a_launch_that_fails_before_the_sandbox_exists_releases_every_lease(monkeypatch, signs, add_signed_in, tmp_path):
    add_signed_in("codex")
    client = FakeClient(fail_at="openshell sandbox create")

    with pytest.raises(Exception):
        _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")))

    assert signs.eligibility("codex")[0]["eligible"] is True
    assert signs.eligibility("codex")[0]["reason"] == "eligible"


def test_a_failure_after_staging_saves_the_rotation_back_before_removing_the_sandbox(monkeypatch, signs, add_signed_in, tmp_path):
    codex = add_signed_in("codex")
    client = FakeClient(fail_at="__SF_OPENSHELL_PAIR_BEGIN__")
    removed: list[str] = []
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda device, name, port, client=None: removed.append(name) or "deleted")

    with pytest.raises(Exception, match="device command failed"):
        _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")))

    assert len(removed) == 1
    assert eligible_again(signs, codex)
    assert files_of(signs, codex, "auth.json") == ROTATED


def test_termination_saves_the_rotation_then_releases_the_lease(monkeypatch, signs, add_signed_in, tmp_path):
    codex = add_signed_in("codex")
    lease = signs.lease("codex", consumer_kind=CONSUMER, consumer_label="OpenShell sandbox box-1",
                        selection=codex, ttl_seconds=3600, external_ref="openshell-device-1-box-1")
    record = SimpleNamespace(
        sandbox_id="openshell-device-1-box-1",
        sandbox_name="box-1",
        device_id="device-1",
        device_port=None,
        provider_leases=[{"provider": "codex", "sign_in_id": codex, "name": "Sign-in 1", "reason": None}],
    )
    assert lease.sign_in_id == codex
    client = FakeClient()
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: _device())
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "deleted")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)

    result = terminate(record, store=_Store(str(tmp_path / "factory.db")), client=client)

    assert result["providers"] == {"saved": ["codex"], "held": []}
    assert result["terminated"] is True
    assert live_leases(signs, consumer_kind=CONSUMER, external_ref="openshell-device-1-box-1") == []
    assert files_of(signs, codex, "auth.json") == ROTATED


def test_termination_holds_the_lease_when_the_device_does_not_confirm_the_removal(monkeypatch, signs, add_signed_in, tmp_path):
    codex = add_signed_in("codex")
    signs.lease("codex", consumer_kind=CONSUMER, consumer_label="OpenShell sandbox box-2",
                selection=codex, ttl_seconds=3600, external_ref="openshell-device-1-box-2")
    record = SimpleNamespace(
        sandbox_id="openshell-device-1-box-2",
        sandbox_name="box-2",
        device_id="device-1",
        device_port=None,
        provider_leases=[{"provider": "codex", "sign_in_id": codex, "name": "Sign-in 1", "reason": None}],
    )
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: _device())
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "error: still running box-2")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)

    with pytest.raises(OpenShellError, match="still running"):
        terminate(record, store=_Store(str(tmp_path / "factory.db")), client=FakeClient())

    assert _live(signs, "openshell-device-1-box-2") == {"codex": "held"}
    assert signs.sign_in(codex)["state"] == "unknown"


def test_the_request_selects_the_named_sign_in(monkeypatch, signs, add_signed_in, tmp_path):
    add_signed_in("codex", identity="first@example.test")
    second = add_signed_in("codex", identity="second@example.test", name="Second")
    client = FakeClient()

    running = _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")),
                      request=_request(sign_ins={"codex": second}))

    assert {row["provider"]: row["sign_in_id"] for row in running.response.sign_ins}["codex"] == second


def eligible_again(signs, sign_in_id: str) -> bool:
    return next(row for row in signs.eligibility("codex") if row["id"] == sign_in_id)["eligible"]


def files_of(signs, sign_in_id: str, filename: str) -> bytes:
    lease = signs.lease("codex", consumer_kind="quota_refresher", consumer_label="check",
                        selection=sign_in_id, ttl_seconds=60)
    try:
        return lease.files[filename]
    finally:
        lease.release()
