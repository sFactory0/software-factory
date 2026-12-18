"""The T3 Connect worker's sandbox adapter: each link is operated through the Sandbox Backend that owns it.

The worker holds one adapter for every link, and links now belong to Modal and Docker Cloud sandboxes alike, so the
adapter chooses per sandbox from its recorded Sandbox Features (ADR 0189, ADR 0210).
"""

from __future__ import annotations

from typing import Any

from sandbox.sandbox_backend import sandbox_backend


class BackendAdapter:
    """Sends each sandbox's T3 Connect operations to the adapter of the backend that launched it."""

    def __init__(self, store: Any, *, modal: Any, docker: Any) -> None:
        self._store = store
        self._modal = modal
        self._docker = docker

    def _for(self, sandbox_id: str) -> Any:
        return self._docker if sandbox_backend(self._store, sandbox_id) == "docker" else self._modal

    def is_running(self, sandbox_id: str, profile: str | None) -> bool:
        return self._for(sandbox_id).is_running(sandbox_id, profile)

    def describe(self, sandbox_id: str, profile: str | None) -> dict:
        return self._for(sandbox_id).describe(sandbox_id, profile)

    def link_proof(self, sandbox_id: str, profile: str | None, payload: dict) -> str:
        return self._for(sandbox_id).link_proof(sandbox_id, profile, payload)

    def apply_config(self, sandbox_id: str, profile: str | None, config: dict) -> None:
        self._for(sandbox_id).apply_config(sandbox_id, profile, config)

    def clear_config(self, sandbox_id: str, profile: str | None) -> None:
        self._for(sandbox_id).clear_config(sandbox_id, profile)


def default_adapter(store: Any) -> BackendAdapter:
    """The adapter the worker uses unless a caller injects one: Modal and Docker Cloud, chosen per sandbox."""
    from ._docker_sandbox import DockerSandboxAdapter
    from ._sandbox import SandboxAdapter

    return BackendAdapter(store, modal=SandboxAdapter(), docker=DockerSandboxAdapter())
