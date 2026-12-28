"""Docker Cloud factory-repository launches receive the scoped Factory Host Connection (ADR 0220)."""

from __future__ import annotations

import base64
import json

from sandbox.core import LaunchRequest
from sandbox.docker._launch import launch

from .test_launch import RecordingRecorder, _request, _wire
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_a_factory_repository_launch_delivers_the_factory_host_connection(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr("sandbox.docker._launch.factory_host_environment", lambda repository: {
        "FACTORY_HOST_SSH_HOST": "factory.example.com",
        "FACTORY_HOST_SSH_USER": "root",
        "FACTORY_HOST_SSH_PORT": "22",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "key-material",
        "FACTORY_HOST_KNOWN_HOSTS": "pin",
        "FACTORY_REPOSITORY_SANDBOX": "1",
    })
    client, _lease, _calls = _wire(monkeypatch)

    launch(_request(), store=object(), client=client, recorder=RecordingRecorder())

    env = client.startup_env()
    assert env["FACTORY_REPOSITORY_SANDBOX"] == "1"
    assert env["FACTORY_HOST_SSH_HOST"] == "factory.example.com"
    assert env["FACTORY_HOST_SSH_PRIVATE_KEY"] == "key-material"
    assert env["FACTORY_HOST_KNOWN_HOSTS"] == "pin"
    assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == "available"
    context = json.loads(base64.b64decode(env["WORKSTATION_CONTEXT_B64"]))
    assert context["access"]["factory_host"] == "available"


def test_a_project_docker_launch_reports_no_factory_host_access(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr("sandbox.docker._launch.factory_host_environment", lambda repository: {})
    client, _lease, _calls = _wire(monkeypatch)

    launch(LaunchRequest(backend="docker", name="box", repo="sFactory0/my-project"), store=object(), client=client)

    env = client.startup_env()
    assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == "none"
    assert "FACTORY_REPOSITORY_SANDBOX" not in env
    assert "FACTORY_HOST_SSH_HOST" not in env
    context = json.loads(base64.b64decode(env["WORKSTATION_CONTEXT_B64"]))
    assert context["access"]["factory_host"] == "none"
