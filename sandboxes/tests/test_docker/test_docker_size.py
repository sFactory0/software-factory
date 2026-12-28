"""The per-launch Docker Cloud size: the named pairs, the Host Default fallback, and the refusals around it (ADR 0210)."""

from __future__ import annotations

import pytest

from sandbox.core import LaunchRequest, validate_launch_request
from sandbox.docker_cloud_sizes import DEFAULT_DOCKER_CLOUD_SIZE
from sandbox.host_config import _sandbox_resources
from sandbox.host_config._registry import REGISTRY
from sandbox.host_config._sandbox_resources import SandboxLimits, docker_cloud_limits
from sandbox.launch_options import LaunchArgumentParser, add_launch_arguments

pytestmark = pytest.mark.slow_sandbox


# Docker Cloud's pairs as the compute sizes table lists them: the oracle is written out here, not read from the table.
DOCKER_PAIRS = [("micro", 1, 2048), ("small", 2, 4096), ("medium", 4, 8192), ("large", 8, 16384), ("xl", 16, 32768)]


@pytest.mark.parametrize(("size", "cpus", "memory_mib"), DOCKER_PAIRS)
def test_each_named_size_launches_with_its_cpu_and_memory(size, cpus, memory_mib):
    assert docker_cloud_limits(size) == SandboxLimits(cpu=cpus, memory_mib=memory_mib, size=size)


def test_an_unconfigured_docker_launch_uses_the_built_in_medium_default():
    assert DEFAULT_DOCKER_CLOUD_SIZE == "medium"
    assert REGISTRY.get("docker_cloud_size").default == "medium"
    assert docker_cloud_limits(None) == SandboxLimits(cpu=4, memory_mib=8192, size="medium")


def test_a_launch_without_a_size_uses_the_saved_host_default(monkeypatch):
    calls = []

    def saved(sandbox_type: str) -> SandboxLimits:
        calls.append(sandbox_type)
        return SandboxLimits(cpu=4, memory_mib=8192)

    monkeypatch.setattr(_sandbox_resources, "sandbox_limits", saved)

    assert docker_cloud_limits(None) == SandboxLimits(cpu=4, memory_mib=8192)
    assert calls == ["docker-cloud"]


def test_an_unknown_size_is_refused_before_any_launch():
    with pytest.raises(ValueError, match="not one of its supported sizes"):
        docker_cloud_limits("gigantic")


def test_a_docker_size_is_accepted_only_for_a_docker_launch():
    validate_launch_request(LaunchRequest(backend="docker", docker_size="large"))

    with pytest.raises(ValueError, match="--docker-size can only be used with --backend docker"):
        validate_launch_request(LaunchRequest(backend="modal", docker_size="large"))
    with pytest.raises(ValueError, match="--docker-size can only be used with --backend docker"):
        validate_launch_request(LaunchRequest(backend="openshell", backend_device="device-1", docker_size="large"))


def test_a_docker_size_outside_the_supported_pairs_is_refused():
    with pytest.raises(ValueError, match="--docker-size must be one of: micro, small, medium, large, xl"):
        validate_launch_request(LaunchRequest(backend="docker", docker_size="gigantic"))


def test_the_command_line_takes_only_the_supported_sizes():
    parser = LaunchArgumentParser()
    add_launch_arguments(parser)

    assert parser.parse_args(["--backend", "docker", "--docker-size", "xl"]).docker_size == "xl"
    assert parser.parse_args(["--backend", "docker"]).docker_size is None
    with pytest.raises(SystemExit):
        parser.parse_args(["--docker-size", "gigantic"])


def test_the_size_control_is_declared_for_the_docker_dialog_and_its_default_is_the_host_default():
    from sandbox.launch_options import LAUNCH_OPTIONS

    option = next(item for item in LAUNCH_OPTIONS if item.name == "docker_size")

    assert option.flag == "--docker-size"
    assert option.default is None
    assert option.dashboard.backends == ("docker",)
    assert option.dashboard.host_default == "docker_cloud_size"
    assert [value for value, _ in option.choices] == [name for name, _, _ in DOCKER_PAIRS]
