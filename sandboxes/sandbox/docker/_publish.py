"""Publish the Development Sandbox environment image to the signed-in Docker Hub account (ADR 0210).

Docker Cloud pulls only Docker Hub references, so the Factory Host copies the exact GHCR manifest for this
revision into `<account>/software-factory-environment`, verifies anonymous pull by digest, and only then
saves that repository as `docker_image_repository`. Each step checks before it writes: a sign-in without
push access stops before any layer moves, and a failure leaves the previously saved repository in place.
One publication runs at a time, in this process, and its progress is kept in memory for the Dashboard.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from sandbox.deployments._admission import start_background
from sandbox.host_config import HostConfig
from sandbox.openshell._image import PUBLISHED_REPOSITORY, published_repository, published_tag
from sandbox.openshell._registry import RegistryError, published_digest as ghcr_digest
from shared.image import _copy

from . import _auth, _hub, _hub_auth
from ._errors import DockerError
from ._launch_request import owner
from ._registry import published_digest as docker_digest

REPOSITORY_KEY = "docker_image_repository"
DOCKER_HUB_HOST = "docker.io"
_HUB_COMPONENT = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
_LINE_LIMIT = 30
_JOB_LOCK = threading.Lock()
_JOB: dict[str, Any] = {"state": "idle", "phase": "", "lines": [], "error": None}

Progress = Callable[[str], None]


class PublishRefused(DockerError):
    """A publication cannot start; the message names the step the operator must complete first."""


class PublishBusy(DockerError):
    """Another publication is still running."""


@dataclass(frozen=True)
class Published:
    repository: str
    tag: str
    digest: str


def namespace_for(account: str | None) -> str:
    """The Docker Hub namespace a sign-in publishes under: its lowercase Docker Hub username."""
    candidate = (account or "").strip().lower()
    if not _HUB_COMPONENT.fullmatch(candidate):
        raise PublishRefused(
            "Docker did not report a Docker Hub username for this sign-in. Sign in with Docker again, then publish."
        )
    return candidate


def suggested_repository(account: str | None) -> str | None:
    """The repository a publication would create for this sign-in, or None when no username is known."""
    try:
        namespace = namespace_for(account)
    except PublishRefused:
        return None
    return f"{DOCKER_HUB_HOST}/{namespace}/{PUBLISHED_REPOSITORY}"


def publish_image(*, progress: Progress, client: httpx.Client | None = None) -> Published:
    """Run every publication step in order; raises DockerError with a message that is safe to show."""
    connection = _auth.load_connection()
    if connection is None:
        raise PublishRefused("Sign in with Docker before publishing the sandbox image.")
    namespace = namespace_for(connection.account)
    repository_path = f"{namespace}/{PUBLISHED_REPOSITORY}"
    tag = published_tag()
    source = published_repository(owner())
    source_path = source.removeprefix("ghcr.io/")
    own_client = client is None
    # Registries answer a layer download with a redirect to their blob CDN; the client must follow it.
    http = client or httpx.Client(follow_redirects=True)
    try:
        progress("Reading the environment image for this revision from GHCR.")
        source_digest = ghcr_digest(source, tag)
        if source_digest is None:
            raise DockerError(
                f"The environment image for this Factory revision is not published on GHCR ({source}:{tag}). "
                "Run the Development Sandbox Environment Image workflow for this revision, make the package public, "
                "then publish again."
            )
        connection = _hub_auth.ensure_registry_token(connection, client=http)
        progress("Checking that this Docker sign-in may push to the repository.")
        destination = _copy.open_registry(
            _copy.DOCKER_HUB,
            repository_path,
            actions="pull,push",
            client=http,
            basic_auth=(namespace, connection.registry_token),
        )
        granted = destination.granted(repository_path)
        if granted is not None and "push" not in granted:
            held = f"Docker granted only {', '.join(sorted(granted))}" if granted else "Docker granted no access"
            raise PublishRefused(
                f"This Docker sign-in cannot push to {DOCKER_HUB_HOST}/{repository_path}. {held}. Sign in with "
                "Docker again with an account that can publish to this namespace."
            )
        progress("Creating the public Docker Hub repository, or confirming it is public.")
        hub_token = _hub_auth.hub_api_token(namespace, connection.registry_token, client=http)
        _hub.ensure_public_repository(namespace, PUBLISHED_REPOSITORY, hub_token, client=http)
        progress("Copying the image from GHCR to Docker Hub. The digest stays the same.")
        origin = _copy.open_registry(_copy.GHCR, source_path, actions="pull", client=http)
        copied = _copy.copy_image(origin, source_path, tag, destination, repository_path, tag, progress=progress)
        if copied != source_digest:
            raise DockerError("The copied image digest does not match the GHCR image. Nothing was saved; publish again.")
        repository = f"{DOCKER_HUB_HOST}/{repository_path}"
        progress("Confirming that Docker Hub serves the image publicly by digest.")
        if docker_digest(repository, tag) != source_digest:
            raise DockerError(
                f"Docker Hub does not serve {repository}:{tag} publicly with the GHCR digest. Nothing was saved."
            )
        progress("Saving the repository that Docker launches use.")
        HostConfig().save(REPOSITORY_KEY, repository)
        return Published(repository=repository, tag=tag, digest=source_digest)
    except RegistryError as exc:
        raise DockerError(str(exc)) from None
    except httpx.HTTPError as exc:
        raise DockerError(f"Docker Hub or GHCR could not be reached ({exc.__class__.__name__}). Retry shortly.") from None
    finally:
        if own_client:
            http.close()


def saved_repository() -> str | None:
    try:
        value = HostConfig().resolve(REPOSITORY_KEY)
    except Exception:  # noqa: BLE001 - an unreadable setting reads as unsaved; the publication overwrites it
        return None
    return (value or "").strip() or None


def current(repository: str) -> bool | None:
    """Whether the saved repository serves this revision's digest; None when either side cannot be read."""
    try:
        source = ghcr_digest(published_repository(owner()), published_tag())
        if source is None:
            return None
        return docker_digest(repository, published_tag()) == source
    except Exception:  # noqa: BLE001 - a status read must not fail the Settings page; unknown stays unknown
        return None


def status() -> dict[str, Any]:
    """The publication state the Dashboard shows: the job, the saved link, the suggestion, and currency."""
    connection = _safe_connection()
    repository = saved_repository()
    running = _job_view()["state"] == "running"
    return {
        "job": _job_view(),
        "repository": repository,
        "suggested": suggested_repository(connection.account) if connection else None,
        "tag": published_tag(),
        "current": None if running or repository is None else current(repository),
    }


def start() -> dict[str, Any]:
    """Begin one publication in the background; refuses before it starts when a step is missing."""
    connection = _auth.load_connection()
    if connection is None:
        raise PublishRefused("Sign in with Docker before publishing the sandbox image.")
    namespace_for(connection.account)
    with _JOB_LOCK:
        if _JOB["state"] == "running":
            raise PublishBusy("An image publication is already running.")
        _JOB.update(state="running", phase="Starting the publication.", lines=[], error=None)
    try:
        start_background(_run, "Docker image publication")
    except Exception:
        _finish(error="The Factory Backend could not start the publication. Retry.")
        raise
    return status()


def _run() -> None:
    try:
        published = publish_image(progress=_progress)
    except DockerError as exc:
        _finish(error=str(exc))
        return
    except Exception:  # noqa: BLE001 - a fixed message keeps any unexpected detail off the Dashboard
        _finish(error="The publication stopped unexpectedly. Nothing was saved; retry.")
        return
    with _JOB_LOCK:
        _JOB.update(state="ready", phase=f"Published {published.repository}:{published.tag}.", error=None)


def _progress(line: str) -> None:
    with _JOB_LOCK:
        _JOB["phase"] = line
        _JOB["lines"] = [*_JOB["lines"], line][-_LINE_LIMIT:]


def _finish(*, error: str) -> None:
    with _JOB_LOCK:
        _JOB.update(state="failed", phase="Publication failed.", error=error)


def _job_view() -> dict[str, Any]:
    with _JOB_LOCK:
        return {key: (list(value) if isinstance(value, list) else value) for key, value in _JOB.items()}


def _safe_connection():
    try:
        return _auth.load_connection()
    except DockerError:
        return None
