"""Docker Cloud launches that hold several accounts of one Provider: staging, failure release and save-back."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest

from sandbox.docker._errors import DockerError
from sandbox.docker._launch import launch, terminate
from sandbox.docker._launch_store import DockerLaunchRecord
from sandbox.github_app import GitHubAppError
from sandbox.sign_ins import ProviderLeases, SignIns

from .test_launch import DIGEST, HANDLE, REPOSITORY, UID, FakeClient, FakeLease, RecordingRecorder, _leases, _request


def _wire_accounts(monkeypatch, leases: ProviderLeases | None) -> None:
    """Launch with the real Provider Plan and staging, and the given leases as this launch's Sign-ins.

    ``leases=None`` keeps the real Sign-in acquisition so a request selection reaches the store.
    """
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    monkeypatch.setattr("sandbox.docker._launch._image_repository", lambda: REPOSITORY)
    monkeypatch.setattr("sandbox.docker._launch.published_digest", lambda repository, tag: DIGEST)
    monkeypatch.setattr("sandbox.docker._launch.issue_for_launch", lambda repository, sandbox_id, **kwargs: {})
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: {"pending": 0})
    monkeypatch.setattr("sandbox.docker._launch._provider_environment", lambda repository, log: {})
    if leases is not None:
        monkeypatch.setattr("sandbox.docker._providers.acquire", lambda store, **kwargs: leases)
    monkeypatch.setattr("sandbox.openshell._providers._provider_plan_files", lambda *args, **kwargs: ({}, {}))


def test_two_codex_accounts_stage_each_credential_in_its_own_home(monkeypatch):
    first = FakeLease("sign-in-1", "Work", {"auth.json": b'{"token":"first"}'})
    second = FakeLease("sign-in-2", "Home", {"auth.json": b'{"token":"second"}'})
    _wire_accounts(monkeypatch, _leases(first, second))
    client = FakeClient()
    recorder = RecordingRecorder()

    running = launch(_request(), store=object(), client=client, recorder=recorder)

    assert client.files["/sandbox/.codex-profile/auth.json"][1] == b'{"token":"first"}'
    assert client.files["/sandbox/.codex-profile-2/auth.json"][1] == b'{"token":"second"}'
    assert client.files["/sandbox/.codex-profile-2/auth.json"][2] == 0o600
    plan = json.loads(base64.b64decode(client.startup_env()["FACTORY_PROVIDER_PLAN_B64"]))
    assert plan["providers"]["codex"]["enabled"] is True
    assert plan["providers"]["claude"]["enabled"] is False
    assert plan["providers"]["claude"]["setup"] == "managed"
    assert plan["accounts"] == {"codex": [
        {"instance_id": "codex-home", "display_name": "Home", "home": "/sandbox/.codex-profile-2"},
    ]}
    assert [(row["sign_in_id"], row["primary"], row["instance_id"]) for row in running.response.sign_ins
            if row["provider"] == "codex"] == [("sign-in-1", True, "codex"), ("sign-in-2", False, "codex-home")]
    assert [row["sign_in_id"] for row in recorder.leases if row["provider"] == "codex"] == ["sign-in-1", "sign-in-2"]


def test_a_docker_launch_with_no_attached_sign_in_plans_codex_and_claude_disabled(monkeypatch):
    _wire_accounts(monkeypatch, _leases())
    client = FakeClient()

    launch(_request(), store=object(), client=client)

    plan = json.loads(base64.b64decode(client.startup_env()["FACTORY_PROVIDER_PLAN_B64"]))
    for provider in ("codex", "claude"):
        assert plan["providers"][provider]["enabled"] is False
        assert plan["providers"][provider]["setup"] == "managed"
    env = client.startup_env()
    assert env["CODEX_RUNTIME_INSTALLED"] == "1" and env["CLAUDE_RUNTIME_INSTALLED"] == "1"


def test_explicit_none_skips_leasing_and_logs_none_not_selected(monkeypatch, tmp_path):
    signs = SignIns(str(tmp_path / "factory.db"))
    codex = signs.create_account("codex", "Work")
    codex_sign_in = codex["sign_ins"][0]["id"]
    attempt = signs.begin_login(codex_sign_in)
    signs.publish_login(
        codex_sign_in, attempt["id"],
        {"auth.json": b'{"tokens":{"access_token":"synthetic-access","refresh_token":"synthetic-refresh"}}'},
        "work@example.test", "work@example.test",
    )
    shared = signs.create_account("antigravity", "Shared")
    signs.set_credentials(
        shared["sign_ins"][0]["id"],
        {"credentials.json": b'{"refresh_token":"synthetic-refresh","client_id":"synthetic-client","client_secret":"synthetic-secret"}'},
        identity="google-subject-1",
    )
    _wire_accounts(monkeypatch, None)
    client = FakeClient()
    recorder = RecordingRecorder()

    running = launch(
        _request(sign_ins={"codex": "none", "antigravity": "none"}),
        store=SimpleNamespace(database=str(tmp_path / "factory.db")), client=client, recorder=recorder,
    )

    assert "Codex Sign-in: none (not_selected)" in recorder.lines
    assert "Antigravity Sign-in: none (not_selected)" in recorder.lines
    rows = {row["provider"]: row for row in running.response.sign_ins}
    assert (rows["codex"]["sign_in_id"], rows["codex"]["reason"]) == (None, "not_selected")
    assert (rows["antigravity"]["sign_in_id"], rows["antigravity"]["reason"]) == (None, "not_selected")
    assert running.response.providers["codex"] == "manual"
    assert running.response.providers["antigravity"] == "manual"
    assert signs.eligibility("codex")[0]["eligible"] is True
    with signs.database.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM sign_in_leases").fetchone()[0] == 0


def test_a_docker_launch_that_fails_after_create_releases_every_account(monkeypatch):
    first, second = FakeLease("sign-in-1", "Work"), FakeLease("sign-in-2", "Home")
    _wire_accounts(monkeypatch, _leases(first, second))

    def fail(repository, sandbox_id, *, backend="openshell"):
        raise GitHubAppError("The Factory has no public URL the sandbox can reach.")

    monkeypatch.setattr("sandbox.docker._launch.issue_for_launch", fail)
    client = FakeClient()

    with pytest.raises(DockerError, match="public URL"):
        launch(_request(), store=object(), client=client)

    assert client.deleted == [HANDLE]
    assert (first.released, second.released) == (1, 1)
    assert (first.held, second.held) == (0, 0)


def test_terminate_saves_each_docker_account_back_to_its_own_sign_in(monkeypatch):
    first, second = FakeLease("sign-in-1", "Work"), FakeLease("sign-in-2", "Home")
    client = FakeClient()
    client.files["/sandbox/.codex-profile/auth.json"] = (HANDLE, b'{"token":"rotated-first"}', 0o600)
    client.files["/sandbox/.codex-profile-2/auth.json"] = (HANDLE, b'{"token":"rotated-second"}', 0o600)
    monkeypatch.setattr("sandbox.docker._providers.reattach", lambda *args, **kwargs: [(0, first), (1, second)])
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: {})
    record = DockerLaunchRecord(
        launch_id="launch-1",
        sandbox_id=f"docker-{UID}",
        sandbox_name="box-abc123",
        provider_leases=[
            {"provider": "codex", "sign_in_id": "sign-in-1", "name": "Codex"},
            {"provider": "codex", "sign_in_id": "sign-in-2", "name": "Codex"},
        ],
    )

    result = terminate(record, store=object(), client=client)

    assert result["providers"] == {"saved": ["codex", "codex"], "held": []}
    assert first.saved == {"auth.json": b'{"token":"rotated-first"}'}
    assert second.saved == {"auth.json": b'{"token":"rotated-second"}'}
    assert (first.released, second.released) == (1, 1)
