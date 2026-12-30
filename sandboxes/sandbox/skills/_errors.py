"""Outcomes of Shared Agent Skill validation and Central Config Store operations."""

from __future__ import annotations


class SkillsError(ValueError):
    """A Shared Agent Skill operation failed with an operator-readable message."""


class SkillsValidationError(SkillsError):
    """A skill bundle broke a required authoring rule and was not committed or injected."""

    def __init__(self, errors: list[str] | tuple[str, ...]):
        self.errors = tuple(errors)
        detail = "; ".join(self.errors) if self.errors else "the skill is invalid"
        super().__init__(f"Shared Agent Skills validation failed: {detail}")


class SkillsStaleError(SkillsError):
    """The config repository moved since the operator loaded it; reload before committing again."""


class SkillsUnavailableError(SkillsError):
    """The config repository or GitHub connection could not be read."""


class SkillsUnconfiguredError(SkillsUnavailableError):
    """No GitHub Organization Connection is available for the config repository."""
