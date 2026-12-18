"""The Workstation Context viewer for a Docker Cloud sandbox: its backend choice and its running check (ADR 0190, ADR 0210)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from sandbox.docker import _access
from sandbox.docker._client import DockerExecResult
from sandbox.workstation import _installed_context as context


class StoppedClient:
    def __init__(self) -> None:
        self.commands: list = []

    def get_sandbox(self, uid: str) -> dict:
        return {"core": {"status": "stopped"}}

    def exec(self, uid: str, cmd, **kwargs) -> DockerExecResult:
        self.commands.append(list(cmd))
        return DockerExecResult(exit_code=0, stdout="{}", stderr="")


class NoRecords:
    def get_sandbox_features(self, sandbox_id: str):
        return None


@pytest.fixture
def docker_store(monkeypatch):
    monkeypatch.setattr("sandbox.apps._store.get_default_store", lambda: NoRecords())


def test_a_stopped_docker_sandbox_is_reported_unavailable_and_is_not_inspected(monkeypatch, docker_store):
    client = StoppedClient()
    monkeypatch.setattr(_access, "docker_client", lambda: client)

    response = context.read_installed_context("docker-abc123")

    assert (response.available, response.reason) == (False, "Sandbox is not running.")
    assert client.commands == []


def test_a_docker_sandbox_id_without_a_uid_is_not_found(monkeypatch, docker_store):
    monkeypatch.setattr(_access, "docker_client", lambda: StoppedClient())

    with pytest.raises(HTTPException) as missing:
        context._handle("docker-", None)

    assert missing.value.status_code == 404
