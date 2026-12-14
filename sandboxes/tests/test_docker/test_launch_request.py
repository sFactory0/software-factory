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


def test_an_unconfigured_repository_keeps_the_published_ghcr_image(monkeypatch):
    monkeypatch.setattr("sandbox.host_config.resolve", lambda name: None)
    monkeypatch.setattr(_launch_request, "_owner", lambda: "sfactory0")
    assert _launch_request.image_repository() == "ghcr.io/sfactory0/software-factory-environment"


def test_a_repository_outside_the_supported_registries_is_refused(monkeypatch):
    monkeypatch.setattr("sandbox.host_config.resolve", lambda name: "example.com/owner/repo")
    with pytest.raises(DockerError, match="docker.io"):
        _launch_request.image_repository()
