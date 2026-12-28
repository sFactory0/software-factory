"""Docker Cloud T3 Code Pairing URLs: the launch's own link and the links minted later, through a scripted exec (ADR 0210)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from sandbox.apps._store import FactoryStateStore
from sandbox.docker import _access, _launch_store
from sandbox.docker._client import DockerExecResult
from sandbox.docker._errors import DockerNotFound
from sandbox.t3_pairing import _docker, _service

pytestmark = pytest.mark.slow_sandbox

SANDBOX = "docker-abc123"
T3_URL = "https://t3-abc.sandbox.docker.test"
LAUNCH_URL = f"{T3_URL}/pair#token=launch-secret"


def _in(hours: int) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


class ScriptedClient:
    """Answers the two management calls the pairing path makes: the sandbox's status, and one exec."""

    def __init__(self, *, status: str | None = "running", exit_code: int = 0, output: str | None = None) -> None:
        self.status = status
        self.exit_code = exit_code
        self.output = output if output is not None else json.dumps(
            {"id": "link-2", "credential": "minted-secret", "label": "Dashboard Pairing", "expiresAt": _in(24)},
        )
        self.commands: list[tuple[list[str], dict]] = []

    def get_sandbox(self, uid: str) -> dict:
        if self.status is None:
            raise DockerNotFound("The sandbox no longer exists.")
        return {"core": {"status": self.status}}

    def exec(self, uid: str, cmd: list[str], *, env=None, working_dir=None, user=None) -> DockerExecResult:
        self.commands.append((list(cmd), dict(env or {})))
        return DockerExecResult(exit_code=self.exit_code, stdout=self.output, stderr="")


@pytest.fixture
def store(tmp_path):
    return FactoryStateStore(tmp_path)


@pytest.fixture
def launched(store):
    """A Docker Cloud launch whose sandbox is recorded with its T3 origin and the link its launch minted."""
    _launch_store.create(store, _launch_store.DockerLaunchRecord(
        launch_id="launch-1",
        sandbox_id=SANDBOX,
        expires_at=_in(24),
        response={"sandbox_id": SANDBOX, "t3_url": T3_URL, "t3_pair_url": LAUNCH_URL},
    ))


@pytest.fixture
def wired(monkeypatch, store, launched):
    """Route the pairing path to the test store and to a scripted client, and return the client."""
    client = ScriptedClient()
    monkeypatch.setattr(_access, "docker_client", lambda: client)
    monkeypatch.setattr(_docker, "get_default_store", lambda: store)
    monkeypatch.setattr("sandbox.apps._store.get_default_store", lambda: store)
    return client


def test_the_listing_offers_the_launch_link_as_active_until_the_sandbox_deadline(wired):
    response = _service.list_sandbox_t3_links(SANDBOX)

    assert response.available is True
    assert response.t3_url == T3_URL
    assert [(link.url, link.status) for link in response.links] == [(LAUNCH_URL, "active")]


def test_generating_mints_a_link_through_the_docker_exec_and_lists_it_after_the_launch_link(wired):
    entry = _service.generate_sandbox_t3_link(SANDBOX)

    assert entry.url == f"{T3_URL}/pair#token=minted-secret"
    assert entry.status == "active"
    assert entry.id == "link-2"
    (cmd, env), = wired.commands
    assert cmd[:6] == ["/usr/local/bin/t3", "auth", "pairing", "create", "--base-dir", "/sandbox/.t3"]
    assert ["--ttl", "24h"] == cmd[cmd.index("--ttl"):cmd.index("--ttl") + 2]
    assert cmd[-1] == "--json"
    assert env["HOME"] == "/sandbox"
    assert "/usr/local/bin" in env["PATH"].split(":")

    listed = _service.list_sandbox_t3_links(SANDBOX)
    assert [link.url for link in listed.links] == [LAUNCH_URL, f"{T3_URL}/pair#token=minted-secret"]


def test_a_recorded_link_past_its_expiry_is_listed_as_expired(wired, store):
    _launch_store.add_pairing_link(store, SANDBOX, {
        "id": "old",
        "url": f"{T3_URL}/pair#token=old-secret",
        "label": "Dashboard Pairing",
        "created_at": "2020-01-01T00:00:00+00:00",
        "expires_at": "2020-01-02T00:00:00+00:00",
    })

    statuses = {link.url: link.status for link in _service.list_sandbox_t3_links(SANDBOX).links}

    assert statuses[f"{T3_URL}/pair#token=old-secret"] == "expired"
    assert statuses[LAUNCH_URL] == "active"


def test_a_stopped_sandbox_lists_no_links_and_mints_none(wired):
    wired.status = "stopped"

    listed = _service.list_sandbox_t3_links(SANDBOX)
    assert (listed.available, listed.reason, listed.links) == (False, "Sandbox is not running.", [])
    with pytest.raises(HTTPException) as refused:
        _service.generate_sandbox_t3_link(SANDBOX)
    assert refused.value.status_code == 409
    assert wired.commands == []


def test_a_failed_pairing_command_mints_no_link_and_records_none(wired, store):
    wired.exit_code = 1

    with pytest.raises(HTTPException) as failed:
        _service.generate_sandbox_t3_link(SANDBOX)

    assert failed.value.status_code == 502
    assert _launch_store.find_by_sandbox(store, SANDBOX).pairing_links == []


def test_a_pairing_command_that_returns_no_credential_is_refused(wired, store):
    wired.output = json.dumps({"id": "link-9"})

    with pytest.raises(HTTPException) as refused:
        _service.generate_sandbox_t3_link(SANDBOX)

    assert refused.value.status_code == 502
    assert _launch_store.find_by_sandbox(store, SANDBOX).pairing_links == []


def test_a_sandbox_with_no_launch_record_is_not_found(wired):
    with pytest.raises(HTTPException) as missing:
        _service.list_sandbox_t3_links("docker-unknown")

    assert missing.value.status_code == 404
