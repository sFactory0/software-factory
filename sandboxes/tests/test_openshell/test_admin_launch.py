"""OpenShell Admin Sandbox launch delivery and Factory API credential wiring (ADR 0220)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from sandbox.openshell._image import policy_text
from sandbox.openshell._launch import launch
from sandbox.trusted_devices._models import DeviceState

from test_launch import DIGEST, FakeClient, FakeStore, _device, _request

pytestmark = pytest.mark.slow_sandbox


def test_an_admin_launch_delivers_the_factory_host_connection_and_ssh_policy(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    admin_env = {
        "FACTORY_HOST_SSH_HOST": "factory.example.com",
        "FACTORY_HOST_SSH_USER": "root",
        "FACTORY_HOST_SSH_PORT": "2222",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "key-material",
        "FACTORY_HOST_KNOWN_HOSTS": "pin",
        "ADMIN_SANDBOX": "1",
    }
    seen = []
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch.issue_for_launch", return_value={}),
        patch("sandbox.openshell._launch._admin_launch_environment", side_effect=lambda admin: seen.append(admin) or admin_env),
        patch(
            "sandbox.openshell._launch.policy_text",
            wraps=__import__("sandbox.openshell._image", fromlist=["policy_text"]).policy_text,
        ) as policy,
    ):
        launch(_request(repo="sFactory0/other-project", admin=True), store=FakeStore(_device()), client=client)

    assert seen == [True]
    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "ADMIN_SANDBOX=1" in create
    assert "FACTORY_HOST_SSH_HOST=factory.example.com" in create
    assert "FACTORY_HOST_SSH_PRIVATE_KEY=key-material" in create
    assert "WORKSTATION_ACCESS_FACTORY_HOST=available" in create
    assert "FACTORY_REPOSITORY_SANDBOX" not in create
    assert policy.call_args.kwargs == {
        "factory_host": None, "ssh_host": "factory.example.com", "ssh_port": 2222,
    }


def test_a_non_admin_launch_gets_no_factory_host_connection_or_ssh_policy_even_for_software_factory(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    seen = []
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch.issue_for_launch", return_value={}),
        patch("sandbox.openshell._launch._admin_launch_environment", side_effect=lambda admin: seen.append(admin) or {}),
        patch(
            "sandbox.openshell._launch.policy_text",
            wraps=__import__("sandbox.openshell._image", fromlist=["policy_text"]).policy_text,
        ) as policy,
    ):
        launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    assert seen == [False]
    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "ADMIN_SANDBOX" not in create
    assert "FACTORY_REPOSITORY_SANDBOX" not in create
    assert "FACTORY_HOST_SSH_HOST" not in create
    assert "WORKSTATION_ACCESS_FACTORY_HOST=none" in create
    assert policy.call_args.kwargs == {"factory_host": None}


def test_an_openshell_launch_delivers_the_minted_factory_api_credential(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    calls = []

    def mint(repository, config, *, admin=False, warn=None):
        calls.append((repository, admin))
        return {"FACTORY_API_TOKEN": "cred-1.secret-token", "FACTORY_API_URL": "https://api.factory.test"}

    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch.issue_for_launch", return_value={}),
        patch("sandbox.openshell._launch._admin_launch_environment", return_value={}),
        patch("sandbox.openshell._launch.mint_launch_credential", side_effect=mint),
    ):
        launch(_request(repo="sFactory0/my-app", admin=True), store=FakeStore(_device()), client=client)
        first = next(command for command in client.commands if "openshell sandbox create" in command)
        launch(_request(name="scratch", admin=False), store=FakeStore(_device()), client=client)
        creates = [command for command in client.commands if "openshell sandbox create" in command]

    assert calls == [("sFactory0/my-app", True), (None, False)]
    assert len(creates) == 2
    for create in (first, creates[1]):
        assert "FACTORY_API_TOKEN=cred-1.secret-token" in create
        assert "FACTORY_API_URL=https://api.factory.test" in create


