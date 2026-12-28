"""Docker is a third Sandbox Backend with the same launch-option boundary as OpenShell (ADR 0210)."""

from __future__ import annotations

import pytest

from sandbox.core import LaunchRequest, validate_launch_request

pytestmark = pytest.mark.slow_sandbox


def _request(**kwargs) -> LaunchRequest:
    return LaunchRequest(name="box", backend="docker", **kwargs)


def test_docker_accepts_a_repository_or_standalone_launch():
    validate_launch_request(_request(repo="owner/repo"))
    validate_launch_request(_request())


def test_docker_refuses_a_trusted_device():
    with pytest.raises(ValueError, match="backend-device"):
        validate_launch_request(_request(backend_device="device-1"))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"from_snapshot": "im-1"},
        {"vm": True},
        {"xfce": True},
        {"memory": 2},
        {"react_native": True},
        {"sops": True},
        {"profile": "work"},
    ],
)
def test_docker_refuses_modal_only_features(kwargs):
    with pytest.raises(ValueError, match="initial Docker scope"):
        validate_launch_request(_request(**kwargs))


def test_an_unknown_backend_is_refused():
    with pytest.raises(ValueError, match="modal"):
        validate_launch_request(LaunchRequest(name="box", backend="unknown"))
