"""Docker Cloud pulls the one Docker Hub environment repository shared by every Sandbox Backend (ADR 0221)."""

from __future__ import annotations

from sandbox.docker import _launch_request


def test_the_shared_docker_hub_repository_is_used(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    assert _launch_request.image_repository() == "docker.io/example-owner/software-factory-environment"


def test_the_public_namespace_is_the_default(monkeypatch):
    monkeypatch.delenv("DOCKERHUB_OWNER", raising=False)
    assert _launch_request.image_repository() == "docker.io/youngmahesh/software-factory-environment"
