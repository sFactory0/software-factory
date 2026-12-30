"""An OpenShell launch leases Sign-ins, stages the exclusive ones, and settles every lease on its way out."""

from __future__ import annotations

import base64
import json
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from sandbox import _launcher_secrets
from sandbox.core import LaunchRequest
from sandbox.openshell._image import published_tag
from sandbox.openshell._launch import launch, terminate
from sandbox.openshell._errors import OpenShellError
from sandbox.sign_in_consumers import live_leases
from sandbox.trusted_devices._models import DeviceRecord, DeviceState

pytestmark = pytest.mark.slow_sandbox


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


def _path(command: str, pattern: str) -> str:
    return re.search(pattern, command).group(1).rstrip("'")


class FakeClient:
    """Scripted device: creates the sandbox, reports each account's credential on read, and can fail one step.

    ``rotated`` maps a sandbox path to what a read reports there (``ROTATED`` otherwise); ``written`` records what
    each staging write stored at a sandbox path.
    """

    def __init__(self, *, fail_at: str | None = None):
        self.commands: list[str] = []
        self.stdins: list[str | None] = []
        self.fail_at = fail_at
        self.rotated: dict[str, bytes] = {}
        self.written: dict[str, bytes] = {}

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
            path = _path(command, r"base64 -w0 (\S+)")
            return {"output": base64.b64encode(self.rotated.get(path, ROTATED)).decode()}
        if "base64 -d >" in command:
            self.written[_path(command, r"base64 -d > (\S+?);")] = base64.b64decode(kwargs.get("stdin") or "")
        return {"output": ""}


class _Store:
    def __init__(self, database: str):
        self.database = database


def _request(**extra) -> LaunchRequest:
    class Request(LaunchRequest):
        sign_ins: dict[str, Any] | None = None

    return Request(backend="openshell", backend_device="device-1", name="box", **extra)


def _launch(monkeypatch, client: FakeClient, store, *, request=None, log_cb=None):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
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
        return launch(request or _request(), store=store, client=client, log_cb=log_cb)


def _live(signs, sandbox_id: str) -> dict[str, list[str]]:
    """The lease states a sandbox holds, per Provider, one state for each of its accounts."""
    rows: dict[str, list[str]] = {}
    for state, lease in live_leases(signs, consumer_kind=CONSUMER, external_ref=sandbox_id):
        rows.setdefault(lease.provider, []).append(state)
    return rows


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
    assert plan["providers"]["codex"]["enabled"] is True
    assert plan["providers"]["codex"]["setup"] == "existing"
    assert plan["providers"]["claude"]["enabled"] is False
    assert plan["providers"]["claude"]["setup"] == "managed"
    assert "CODEX_RUNTIME_INSTALLED=1" in create and "CLAUDE_RUNTIME_INSTALLED=1" in create
    assert "files" not in plan
    assert any("/.codex-profile/auth.json" in command and "base64 -d" in command for command in client.commands)
    assert any("factory-providers-ready" in command for command in client.commands)
    assert running.response.providers == {
        "antigravity": "manual", "opencode": "host-key", "codex": "host-sign-in", "claude": "manual",
    }
    by_provider = {row["provider"]: row for row in running.response.sign_ins}
    assert (by_provider["codex"]["sign_in_id"], by_provider["codex"]["name"]) == (codex, "Sign-in 1")
    assert (by_provider["codex"]["primary"], by_provider["codex"]["instance_id"]) == (True, "codex")
    assert by_provider["claude"]["reason"] == "none_configured"
    assert set(_live(signs, running.response.sandbox_id)) == {"codex", "opencode"}


def test_a_launch_with_no_available_sign_in_plans_codex_and_claude_disabled(monkeypatch, signs, add_signed_in, tmp_path):
    busy = add_signed_in("codex")
    signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="other", selection=busy,
                ttl_seconds=3600, external_ref="other-sandbox")
    client = FakeClient()

    running = _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")))

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    plan = json.loads(base64.b64decode(re.search(r"FACTORY_PROVIDER_PLAN_B64=(\S+)", create).group(1)))
    for provider in ("codex", "claude"):
        assert plan["providers"][provider]["enabled"] is False
        assert plan["providers"][provider]["setup"] == "managed"
    assert "CODEX_RUNTIME_INSTALLED=1" in create and "CLAUDE_RUNTIME_INSTALLED=1" in create
    assert running.response.providers["codex"] == "manual"
    assert running.response.providers["claude"] == "manual"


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

    assert _live(signs, "openshell-device-1-box-2") == {"codex": ["held"]}
    assert signs.sign_in(codex)["state"] == "unknown"


def test_the_request_selects_the_named_sign_in(monkeypatch, signs, add_signed_in, tmp_path):
    add_signed_in("codex", identity="first@example.test")
    second = add_signed_in("codex", identity="second@example.test", name="Second")
    client = FakeClient()

    running = _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")),
                      request=_request(sign_ins={"codex": second}))

    assert {row["provider"]: row["sign_in_id"] for row in running.response.sign_ins}["codex"] == second


def test_explicit_none_skips_leasing_and_logs_none_not_selected(monkeypatch, signs, add_signed_in, tmp_path):
    add_signed_in("codex")
    add_signed_in("antigravity", identity="google-subject-1", name="Shared")
    client = FakeClient()
    logs: list[str] = []

    running = _launch(
        monkeypatch, client, _Store(str(tmp_path / "factory.db")),
        request=_request(sign_ins={"codex": "none", "antigravity": "none"}),
        log_cb=logs.append,
    )

    assert "Codex Sign-in: none (not_selected)" in logs
    assert "Antigravity Sign-in: none (not_selected)" in logs
    rows = {row["provider"]: row for row in running.response.sign_ins}
    assert (rows["codex"]["sign_in_id"], rows["codex"]["reason"]) == (None, "not_selected")
    assert (rows["antigravity"]["sign_in_id"], rows["antigravity"]["reason"]) == (None, "not_selected")
    assert running.response.providers["codex"] == "manual"
    assert running.response.providers["antigravity"] == "manual"
    assert _live(signs, running.response.sandbox_id) == {}
    assert signs.eligibility("codex")[0]["eligible"] is True


def test_two_codex_accounts_stage_each_credential_in_its_own_home_and_plan_the_second(monkeypatch, signs, add_account, tmp_path):
    first_files = {"auth.json": b'{"tokens":{"access_token":"first","refresh_token":"first-r"}}'}
    second_files = {"auth.json": b'{"tokens":{"access_token":"second","refresh_token":"second-r"}}'}
    first_account, first = add_account("codex", identity="first@example.test", name="Work", files=first_files)
    second_account, second = add_account("codex", identity="second@example.test", name="Home", files=second_files)
    client = FakeClient()

    running = _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")),
                      request=_request(sign_ins={"codex": [first_account, second_account]}))

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    plan = json.loads(base64.b64decode(re.search(r"FACTORY_PROVIDER_PLAN_B64=(\S+)", create).group(1)))
    assert plan["providers"]["codex"]["home"] == "/sandbox/.codex-profile"
    assert plan["accounts"] == {"codex": [
        {"instance_id": "codex-home", "display_name": "Home", "home": "/sandbox/.codex-profile-2"},
    ]}
    assert client.written["/sandbox/.codex-profile/auth.json"] == first_files["auth.json"]
    assert client.written["/sandbox/.codex-profile-2/auth.json"] == second_files["auth.json"]
    assert [
        (row["sign_in_id"], row["account_id"], row["account_name"], row["primary"], row["instance_id"])
        for row in running.response.sign_ins if row["provider"] == "codex"
    ] == [(first, first_account, "Work", True, "codex"), (second, second_account, "Home", False, "codex-home")]
    assert running.response.providers["codex"] == "host-sign-in"
    assert _live(signs, running.response.sandbox_id)["codex"] == ["active", "active"]


def test_a_launch_that_fails_before_the_sandbox_exists_releases_every_account_lease(monkeypatch, signs, add_account, tmp_path):
    first_account, _ = add_account("codex", identity="first@example.test", name="Work")
    second_account, _ = add_account("codex", identity="second@example.test", name="Home")
    client = FakeClient(fail_at="openshell sandbox create")

    with pytest.raises(Exception):
        _launch(monkeypatch, client, _Store(str(tmp_path / "factory.db")),
                request=_request(sign_ins={"codex": [first_account, second_account]}))

    rows = signs.eligibility("codex")
    assert len(rows) == 2 and all(row["eligible"] for row in rows)


def _record_of(sandbox_id: str, sandbox_name: str, leases: list[tuple[str, str]]) -> SimpleNamespace:
    """A Sandbox Features record whose provider rows name each leased Sign-in, primary first."""
    return SimpleNamespace(
        sandbox_id=sandbox_id,
        sandbox_name=sandbox_name,
        device_id="device-1",
        device_port=None,
        provider_leases=[
            {"provider": provider, "sign_in_id": sign_in_id, "name": "Sign-in 1", "reason": None}
            for provider, sign_in_id in leases
        ],
    )


def _stub_teardown(monkeypatch, *, removal: str = "deleted") -> None:
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: _device())
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: removal)
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda *args, **kwargs: None)


def test_termination_saves_each_account_back_to_its_own_sign_in(monkeypatch, signs, add_account, tmp_path):
    _, first = add_account("codex", identity="first@example.test", name="Work",
                           files={"auth.json": b'{"tokens":{"refresh_token":"first"}}'})
    _, second = add_account("codex", identity="second@example.test", name="Home",
                            files={"auth.json": b'{"tokens":{"refresh_token":"second"}}'})
    ref = "openshell-device-1-box-4"
    for sign_in_id in (first, second):
        signs.lease("codex", consumer_kind=CONSUMER, consumer_label="OpenShell sandbox box-4",
                    selection=sign_in_id, ttl_seconds=3600, external_ref=ref)
    record = _record_of(ref, "box-4", [("codex", first), ("codex", second)])
    rotated_first = b'{"tokens":{"refresh_token":"first-rotated"}}'
    rotated_second = b'{"tokens":{"refresh_token":"second-rotated"}}'
    client = FakeClient()
    client.rotated = {
        "/sandbox/.codex-profile/auth.json": rotated_first,
        "/sandbox/.codex-profile-2/auth.json": rotated_second,
    }
    _stub_teardown(monkeypatch)

    result = terminate(record, store=_Store(str(tmp_path / "factory.db")), client=client)

    assert result["providers"] == {"saved": ["codex", "codex"], "held": []}
    assert live_leases(signs, consumer_kind=CONSUMER, external_ref=ref) == []
    assert files_of(signs, first, "auth.json") == rotated_first
    assert files_of(signs, second, "auth.json") == rotated_second


def test_an_unreadable_second_account_holds_only_its_own_sign_in(monkeypatch, signs, add_account, tmp_path):
    _, first = add_account("codex", identity="first@example.test", name="Work")
    _, second = add_account("codex", identity="second@example.test", name="Home")
    ref = "openshell-device-1-box-5"
    for sign_in_id in (first, second):
        signs.lease("codex", consumer_kind=CONSUMER, consumer_label="OpenShell sandbox box-5",
                    selection=sign_in_id, ttl_seconds=3600, external_ref=ref)
    record = _record_of(ref, "box-5", [("codex", first), ("codex", second)])
    client = FakeClient()
    client.rotated = {"/sandbox/.codex-profile-2/auth.json": b""}
    _stub_teardown(monkeypatch)

    result = terminate(record, store=_Store(str(tmp_path / "factory.db")), client=client)

    assert result["providers"] == {"saved": ["codex"], "held": ["codex"]}
    assert _live(signs, ref) == {"codex": ["held"]}
    assert signs.sign_in(second)["state"] == "unknown"
    assert signs.sign_in(first)["state"] == "ready"


def eligible_again(signs, sign_in_id: str) -> bool:
    return next(row for row in signs.eligibility("codex") if row["id"] == sign_in_id)["eligible"]


def files_of(signs, sign_in_id: str, filename: str) -> bytes:
    lease = signs.lease("codex", consumer_kind="quota_refresher", consumer_label="check",
                        selection=sign_in_id, ttl_seconds=60)
    try:
        return lease.files[filename]
    finally:
        lease.release()


def test_provider_environment_reads_provider_credentials_with_supported_arguments(tmp_path, monkeypatch):
    from sandbox.openshell._launch_request import provider_environment

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setattr("sandbox.openshell._launch_request.resolve_factory_root", lambda: tmp_path)
    (tmp_path / ".env").write_text("EXA_API_KEY=exa-value\nCONTEXT7_API_KEY=context7-value\n")
    log: list[str] = []

    env = provider_environment(None, log.append)

    assert env == {"EXA_API_KEY": "exa-value", "CONTEXT7_API_KEY": "context7-value"}
    assert log == []


def test_provider_environment_does_not_swallow_an_invalid_call(monkeypatch):
    from sandbox.openshell._launch_request import provider_environment

    def wrong_signature(**kwargs):
        raise TypeError("unexpected keyword argument")

    monkeypatch.setattr(_launcher_secrets, "provider_launch_env", wrong_signature)
    with pytest.raises(TypeError):
        provider_environment(None, lambda line: None)
