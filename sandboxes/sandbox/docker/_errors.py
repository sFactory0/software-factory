"""Failure types for Docker Cloud Sandboxes, mapped to Dashboard outcomes by the launch layer."""

from __future__ import annotations


class DockerError(RuntimeError):
    """A Docker Cloud request or sandbox operation failed with a safe, readable message."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class DockerAuthError(DockerError):
    """The Docker connection is missing, expired, revoked, or lacks Cloud Sandboxes access."""


class DockerNotFound(DockerError):
    """The Docker resource no longer exists."""


class DockerUnavailable(DockerError):
    """Docker Cloud could not be reached or returned a retryable server failure."""


class DockerCancelled(RuntimeError):
    """The operator cancelled the launch before it finished."""
