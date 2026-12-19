"""The Modal seam for working copies: profile scope, Volumes and sandbox liveness.

``ModalAdapter`` is the only place this package calls Modal. Tests replace it with an in-memory fake.
"""

from __future__ import annotations

import os
from typing import Any

import modal

from sandbox.profiles import get_active_profile_name, get_client_for_profile, load_profiles_config

# What a recorded sandbox is doing, as far as Modal can say.
RUNNING, FINISHED, ABSENT, MISMATCHED, UNKNOWN = "running", "finished", "absent", "mismatched", "unknown"
STOPPED = frozenset({FINISHED, ABSENT})


class ModalAdapter:
    def scope(self, profile: str | None) -> tuple[str | None, str, Any]:
        """(Modal Profile, environment, client). Raises ValueError unless exactly one configured profile applies."""
        configured = load_profiles_config()
        profile = profile or get_active_profile_name()
        if profile == "all" or (profile and profile not in configured):
            raise ValueError("Choose one configured Modal Profile")
        environment = configured.get(profile, {}).get("environment") or os.environ.get("MODAL_ENVIRONMENT", "main")
        return profile, environment, get_client_for_profile(profile) if profile else None

    def configured_profiles(self) -> dict[str, dict[str, Any]]:
        return load_profiles_config()

    def client_for(self, profile: str | None) -> Any:
        return get_client_for_profile(profile) if profile else None

    def volume(self, name: str, *, client: Any, environment: str | None, create: bool = False) -> Any:
        options = {"environment_name": environment} if environment else {}
        return modal.Volume.from_name(name, version=2, create_if_missing=create, client=client, **options)

    def liveness(self, *, client: Any, environment: str | None, app: str, name: str,
                 sandbox_id: str | None, tag: str) -> str:
        """One of running, finished, absent, mismatched (another sandbox answers to the name), unknown."""
        try:
            sandbox = _lookup(client=client, environment=environment, app=app, name=name, sandbox_id=sandbox_id, tag=tag)
            if sandbox is None:
                return MISMATCHED
            return RUNNING if sandbox.poll() is None else FINISHED
        except modal.exception.NotFoundError:
            return ABSENT
        except (KeyError, ValueError, TypeError, modal.exception.Error):
            return UNKNOWN


def _lookup(*, client: Any, environment: str | None, app: str, name: str, sandbox_id: str | None, tag: str) -> Any:
    if sandbox_id:
        try:
            return modal.Sandbox.from_id(sandbox_id, client=client)
        except modal.exception.InvalidError:
            pass  # A malformed recorded id identifies nothing; the name still can.
    options = {"environment_name": environment} if environment else {}
    sandbox = modal.Sandbox.from_name(app, name, include_terminated=True, client=client, **options)
    return sandbox if sandbox.get_tags().get(tag) == name else None
