"""Required App Template integration checks before recording a feature claim."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppTemplateVerification:
    passed: bool
    messages: tuple[str, ...]


def verify_app_template_project(project_dir: Path, *, dependencies_installed: bool,
                                committed: bool, expected_commit: str | None) -> AppTemplateVerification:
    """Run typecheck/build and require a clean committed revision."""
    messages: list[str] = []
    if not dependencies_installed:
        messages.append("dependency installation did not complete successfully")
        return AppTemplateVerification(False, tuple(messages))
    if not committed or not expected_commit:
        messages.append("the scaffolded project has no verified commit")
        return AppTemplateVerification(False, tuple(messages))

    for label, command in (("typecheck", ["pnpm", "typecheck"]), ("production build", ["pnpm", "build"])):
        result = subprocess.run(command, cwd=str(project_dir), capture_output=True, text=True, check=False)
        if result.returncode:
            detail = (result.stderr or result.stdout).strip().splitlines()
            tail = "\n".join(detail[-12:])
            messages.append(f"{label} failed (exit {result.returncode})" + (f":\n{tail}" if tail else "."))
            return AppTemplateVerification(False, tuple(messages))
        messages.append(f"{label} passed")

    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=str(project_dir), capture_output=True, text=True, check=False,
    )
    if head.returncode or head.stdout.strip() != expected_commit:
        messages.append("project HEAD changed during verification")
        return AppTemplateVerification(False, tuple(messages))
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=str(project_dir), capture_output=True, text=True, check=False,
    )
    if status.returncode or status.stdout.strip():
        messages.append("project has uncommitted changes after verification")
        return AppTemplateVerification(False, tuple(messages))
    return AppTemplateVerification(True, tuple(messages))
