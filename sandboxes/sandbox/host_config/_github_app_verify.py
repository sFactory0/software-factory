"""Verify a saved GitHub App with GitHub before its private key is stored (ADR 0202)."""

from __future__ import annotations

from ._errors import Rejected, Unavailable


def verify_github_app_private_key(value: str) -> None:
    """Check that the App ID, installation ID, and private key belong together.

    The App ID and installation ID are saved first; the key is saved last, so this hook reads
    the pair the operator already stored and never writes anything itself.
    """
    from sandbox.github_app._client import (
        GitHubAppCredentials,
        GitHubAppError,
        verify_credentials,
    )

    from ._service import HostConfig

    config = HostConfig()
    app_id = (config.resolve("github_app_id") or "").strip()
    installation_id = (config.resolve("github_app_installation_id") or "").strip()
    if not app_id or not installation_id:
        raise Rejected("Save the GitHub App ID and installation ID before the private key.")
    try:
        verify_credentials(GitHubAppCredentials(app_id, installation_id, value))
    except GitHubAppError as exc:
        if exc.status is None:
            raise Unavailable(
                "GitHub could not be reached, so the GitHub App could not be verified. Try again."
            ) from None
        raise Rejected(str(exc)) from None
