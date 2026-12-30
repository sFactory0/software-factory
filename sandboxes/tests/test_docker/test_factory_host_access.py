"""Docker Cloud Admin Sandbox launches receive the scoped Factory Host Connection (ADR 0220)."""

from __future__ import annotations

import base64
import json

from sandbox.core import LaunchRequest
from sandbox.docker._launch import launch

from .test_launch import RecordingRecorder, _request, _wire
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_an_admin_launch_delivers_the_factory_host_connection(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    seen = []
    admin_env = {
        "FACTORY_HOST_SSH_HOST": "factory.example.com",
        "FACTORY_HOST_SSH_USER": "root",
        "FACTORY_HOST_SSH_PORT": "22",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "key-material",
        "FACTORY_HOST_KNOWN_HOSTS": "pin",
        "ADMIN_SANDBOX": "1",
    }
    monkeypatch.setattr(
        "sandbox.docker._launch.admin_launch_environment",
        lambda admin: seen.append(admin) or admin_env,
    )
    client, _lease, _calls = _wire(monkeypatch)

    launch(LaunchRequest(backend="docker", name="box", repo="sFactory0/other-project", admin=True), store=object(), client=client, recorder=RecordingRecorder())

    assert seen == [True]
    env = client.startup_env()
    assert env["ADMIN_SANDBOX"] == "1"
    assert "FACTORY_REPOSITORY_SANDBOX" not in env
    assert env["FACTORY_HOST_SSH_HOST"] == "factory.example.com"
    assert env["FACTORY_HOST_SSH_PRIVATE_KEY"] == "key-material"
    assert env["FACTORY_HOST_KNOWN_HOSTS"] == "pin"
    assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == "available"
    context = json.loads(base64.b64decode(env["WORKSTATION_CONTEXT_B64"]))
    assert context["access"]["factory_host"] == "available"


def test_a_non_admin_docker_launch_reports_no_factory_host_access_even_for_software_factory(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    seen = []
    monkeypatch.setattr(
        "sandbox.docker._launch.admin_launch_environment",
        lambda admin: seen.append(admin) or {},
    )
    client, _lease, _calls = _wire(monkeypatch)

    launch(
        LaunchRequest(backend="docker", name="box", repo="sFactory0/software-factory"),
        store=object(), client=client,
    )

    assert seen == [False]
    env = client.startup_env()
    assert env["WORKSTATION_ACCESS_FACTORY_HOST"] == "none"
    assert "ADMIN_SANDBOX" not in env
    assert "FACTORY_REPOSITORY_SANDBOX" not in env
    assert "FACTORY_HOST_SSH_HOST" not in env
    context = json.loads(base64.b64decode(env["WORKSTATION_CONTEXT_B64"]))
    assert context["access"]["factory_host"] == "none"


def test_a_docker_launch_delivers_the_minted_factory_api_credential(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr("sandbox.docker._launch.admin_launch_environment", lambda admin: {})
    calls = []

    def mint(repository, config, *, admin=False, warn=None):
        calls.append((repository, admin))
        return {"FACTORY_API_TOKEN": "cred-1.secret-token", "FACTORY_API_URL": "https://api.factory.test"}

    monkeypatch.setattr("sandbox.docker._launch.mint_launch_credential", mint)
    client, _lease, _calls = _wire(monkeypatch)
    launch(LaunchRequest(backend="docker", name="box", repo="sFactory0/my-app", admin=True), store=object(), client=client)
    client2, _lease2, _calls2 = _wire(monkeypatch)
    launch(LaunchRequest(backend="docker", name="scratch"), store=object(), client=client2)

    assert calls == [("sFactory0/my-app", True), (None, False)]
    for started in (client, client2):
        env = started.startup_env()
        assert env["FACTORY_API_TOKEN"] == "cred-1.secret-token"
        assert env["FACTORY_API_URL"] == "https://api.factory.test"
