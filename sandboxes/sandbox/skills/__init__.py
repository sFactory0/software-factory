"""Shared Agent Skills: config-repo source, validation, Dashboard API and host-side launch injection."""

from __future__ import annotations

from ._bundle import (
    SKILLS_PREFIX,
    SKILLS_ROOT,
    CommitResult,
    SkillChange,
    SkillsSnapshot,
    load_public_defaults,
    snapshot_view,
)
from ._errors import (
    SkillsError,
    SkillsStaleError,
    SkillsUnavailableError,
    SkillsUnconfiguredError,
    SkillsValidationError,
)
from ._inject import launch_files, modal_startup_files
from ._routes import router, create_router
from ._store import SkillsService, default_service, load_skills_for_launch
from ._validate import validate_skills_bundle

__all__ = [
    "CommitResult",
    "SKILLS_PREFIX",
    "SKILLS_ROOT",
    "SkillChange",
    "SkillsError",
    "SkillsService",
    "SkillsSnapshot",
    "SkillsStaleError",
    "SkillsUnavailableError",
    "SkillsUnconfiguredError",
    "SkillsValidationError",
    "create_router",
    "default_service",
    "launch_files",
    "load_public_defaults",
    "load_skills_for_launch",
    "modal_startup_files",
    "router",
    "snapshot_view",
    "validate_skills_bundle",
]
