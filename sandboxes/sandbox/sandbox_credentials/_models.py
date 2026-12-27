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
        """The bare repository name used by repository environment record paths; empty for a feedback-only credential."""
        return self.repository.rsplit("/", 1)[-1]

    def allows(self, action: str) -> bool:
        # A feedback-only credential has no repository, so it can never read or write repository environment records.
        if action == "project-records" and not self.repository:
            return False
        return action in self.actions
