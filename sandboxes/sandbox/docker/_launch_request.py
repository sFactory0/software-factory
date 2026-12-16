"""Resolve one Docker Cloud Launch Request into its image, repository, name, context, and provider environment."""

from __future__ import annotations

import re
from uuid import uuid4

from shared.image import manifest_digest

from sandbox.core import LaunchRequest
from sandbox.openshell._errors import OpenShellError
from sandbox.openshell._image import published_tag
from sandbox.openshell._launch_request import (
    default_name as _default_name,
    layers as _layers,
    owner as _owner,
    provider_environment as _provider_environment,
    repository as _openshell_repository,
    sign_in_selections as sign_in_selections,
)
from sandbox.provenance import LaunchRepository
from sandbox.workstation import WorkstationContext

from ._errors import DockerError

# Docker Cloud accepts a display name of at most 64 characters drawn from this alphabet.
# The six-hex suffix keeps two launches of the same repository apart.
NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{0,64}$")
NAME_LIMIT = 64
NAME_SUFFIX = 6

CAPABILITIES = ("browser", "docker-cloud", "t3")


def repository(req: LaunchRequest) -> LaunchRepository | None:
    """The repository a Launch Request names, with Docker's own failure type."""
    try:
        return _openshell_repository(req)
    except OpenShellError as exc:
        raise DockerError(str(exc)) from None


def default_name(repository: LaunchRepository | None) -> str:
    return _default_name(repository)


def layers(req: LaunchRequest) -> tuple[str, ...]:
    return _layers(req)


def owner() -> str:
    return _owner()


def image_repository() -> str:
    """The configured public Docker Hub mirror Docker Cloud pulls (ADR 0210).

    Docker Cloud refuses ``ghcr.io`` inline references. There is no fallback: an
    unconfigured or invalid mirror stops the launch before any registry or Docker call.
    """
    from sandbox.host_config import REGISTRY, Rejected, resolve

    raw = (resolve("docker_image_repository") or "").strip()
    if not raw:
        raise DockerError(
            "Docker image repository is not set, so Docker Cloud cannot pull the Development Sandbox "
            "environment image. In Factory Settings > Connections > Docker, set it to the public Docker Hub "
            "mirror produced by the Development Sandbox Environment Image workflow, such as "
            "docker.io/<account>/software-factory-environment, then retry."
        )
    try:
        return REGISTRY.get("docker_image_repository").validate(raw)
    except Rejected as exc:
        raise DockerError(
            "The Docker image repository setting in Factory Settings > Connections > Docker is invalid: "
            f"{exc}"
        ) from None


def image_tag(req: LaunchRequest) -> str:
    """The fingerprint tag of the environment image this launch needs."""
    return published_tag(layers=_layers(req))


def sandbox_name(base: str) -> str:
    """A Docker display name within its alphabet and length limit, ending in six hex characters."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", (base or "").strip()).strip("-_")
    stem = stem[: NAME_LIMIT - NAME_SUFFIX - 1].rstrip("-_") or "sandbox"
    name = f"{stem}-{uuid4().hex[:NAME_SUFFIX]}"
    if not NAME_PATTERN.fullmatch(name):
        raise DockerError("The Docker sandbox name is not valid.")
    return name


def provider_environment(repository: LaunchRepository | None, log) -> dict[str, str]:
    """Read the Host-held Provider credentials once, with the same sources Modal uses."""
    return _provider_environment(repository, log)


def workstation_context(
    req: LaunchRequest,
    name: str,
    repository: str | None,
    *,
    repository_access: bool = False,
    provider_access: dict[str, str] | None = None,
) -> WorkstationContext:
    """The Workstation Context a Docker Cloud sandbox reports; it has no parent Trusted Device."""
    capabilities = list(CAPABILITIES)
    if req.modal:
        capabilities.append("modal")
    access = {
        "github": "repository-read-write" if repository_access else "none",
        "factory_host": "none",
    }
    if provider_access:
        access.update(provider_access)
    return WorkstationContext(
        kind="docker-sandbox",
        backend="docker",
        isolation="container",
        sandbox_id=name,
        repository=repository,
        manifest_version=1,
        manifest_digest=manifest_digest(),
        capabilities=tuple(sorted(set(capabilities))),
        access=access,
    )
