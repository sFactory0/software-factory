"""The Docker Cloud image repository is configured explicitly because Docker refuses GHCR."""

from __future__ import annotations

import pytest

from sandbox.docker import _launch_request
from sandbox.docker._errors import DockerError


def test_the_configured_docker_hub_mirror_is_used(monkeypatch):
    monkeypatch.setattr(
        "sandbox.host_config.resolve",
        lambda name: "docker.io/youngmahesh/software-factory-environment" if name == "docker_image_repository" else None,
    )
    assert _launch_request.image_repository() == "docker.io/youngmahesh/software-factory-environment"


def test_a_docker_hub_alias_is_normalized(monkeypatch):
    monkeypatch.setattr(
        "sandbox.host_config.resolve",
        lambda name: "index.docker.io/example-owner/software-factory-environment",
    )
    assert _launch_request.image_repository() == "docker.io/example-owner/software-factory-environment"


def test_an_unconfigured_repository_is_refused_before_choosing_an_image(monkeypatch):
    monkeypatch.setattr("sandbox.host_config.resolve", lambda name: None)
    with pytest.raises(DockerError, match="Docker image repository is not set") as caught:
        _launch_request.image_repository()
    assert "Development Sandbox Environment Image workflow" in str(caught.value)


@pytest.mark.parametrize(
    "value",
    [
        "example.com/owner/repo",
        "ghcr.io/sfactory0/software-factory-environment",
        "dhi.io/owner/repo",
        "docker.io/owner/repo:tag",
        "docker.io/owner/repo@sha256:abc",
        "docker.io/owner",
        "docker.io/Owner/repo",
    ],
)
def test_a_repository_outside_the_supported_mirror_is_refused(monkeypatch, value):
    monkeypatch.setattr("sandbox.host_config.resolve", lambda name: value)
    with pytest.raises(DockerError, match="Docker image repository setting"):
        _launch_request.image_repository()
