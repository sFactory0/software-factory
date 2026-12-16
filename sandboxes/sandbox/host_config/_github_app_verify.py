"""Verify a saved GitHub App with GitHub before its private key is stored (ADR 0202, 0219)."""

from __future__ import annotations

from ._errors import Rejected, Unavailable


def verify_github_app_private_key(value: str) -> None:
    """Check that the App ID and private key belong together, and the installation when one is saved."""
    from sandbox.github_app._client import (
        GitHubAppCredentials,
        GitHubAppError,
        validate_installation_details,
        verify_app_identity,
        verify_credentials,
    )

    from ._service import HostConfig

    config = HostConfig()
    app_id = (config.resolve("github_app_id") or "").strip()
    installation_id = (config.resolve("github_app_installation_id") or "").strip()
    if not app_id:
        raise Rejected("Save the GitHub App ID before its private key.")
    try:
        if installation_id:
            details = verify_credentials(GitHubAppCredentials(app_id, installation_id, value))
            validate_installation_details(details)
        else:
            verify_app_identity(app_id, value)
    except GitHubAppError as exc:
        if exc.status is None:
            raise Unavailable(
                "GitHub could not be reached, so the GitHub App could not be verified. Try again."
            ) from None
        raise Rejected(str(exc)) from None
