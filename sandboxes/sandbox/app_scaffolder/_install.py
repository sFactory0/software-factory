"""Dependency installation for a scaffolded project."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class InstallOutcome:
    installed: bool = False
    message: str | None = None


def install_dependencies(project_dir: Path) -> InstallOutcome:
    """Run ordinary `pnpm install` in the generated project."""
    if not shutil.which("pnpm"):
        return InstallOutcome(
            message=f"pnpm was not found on PATH; install it and run `pnpm install` in {project_dir}."
        )
    result = subprocess.run(["pnpm", "install", "--prefer-offline"], cwd=str(project_dir), check=False)
    if result.returncode != 0:
        return InstallOutcome(
            message=f"`pnpm install` failed (see its output above). Fix the cause, then run it again in {project_dir}."
        )
    return InstallOutcome(installed=True)
