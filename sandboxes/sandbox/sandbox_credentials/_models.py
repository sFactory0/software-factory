"""The repository scope a Development Sandbox credential grants."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SandboxCredentialScope:
    """One credential's repository and the API actions it may perform there."""

    credential_id: str
    repository: str
    actions: frozenset[str]

    @property
    def repository_name(self) -> str:
        """The bare repository name used by Project Record paths."""
        return self.repository.rsplit("/", 1)[-1]

    def allows(self, action: str) -> bool:
        return action in self.actions
