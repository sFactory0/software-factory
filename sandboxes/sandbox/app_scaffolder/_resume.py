"""Resume a create-app run that stopped after scaffolding: push without regenerating files.

`create-app --resume --github` verifies the existing committed checkout and runs the GitHub push
(and optional deploy) again. It never rewrites or commits project files.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from sandbox.app_scaffolder._contracts import AppScaffoldRequest, AppScaffoldResult
from sandbox.app_scaffolder._template import resolve_app_template_dir


class ResumeError(ValueError):
    """The existing checkout cannot be resumed safely without regenerating or rewriting project files."""


def _git(project_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(project_dir), *args], capture_output=True, text=True, check=False
    )


def _committed_head(project_dir: Path) -> tuple[str, str]:
    head = _git(project_dir, "rev-parse", "--verify", "HEAD")
    if head.returncode or not head.stdout.strip():
        raise ResumeError(
            f"{project_dir} has no committed scaffold to resume. Finish or commit the first create-app run, then "
            "retry; --resume never regenerates project files."
        )
    status = _git(project_dir, "status", "--porcelain")
    if status.returncode or status.stdout.strip():
        raise ResumeError(
            f"{project_dir} has uncommitted changes. Commit or discard them first; --resume pushes exactly the "
            "committed scaffold and never writes project files."
        )
    branch = _git(project_dir, "branch", "--show-current")
    return head.stdout.strip(), branch.stdout.strip() if branch.returncode == 0 else ""


def resume_scaffold(
    req: AppScaffoldRequest, *, repo_root: Path | None = None
) -> AppScaffoldResult:
    """Verify an existing committed scaffold and describe it as if `scaffold_app` had just returned it."""
    del repo_root  # kept for callers that pass it to other scaffolder seams
    project_dir = req.project_dir.resolve()
    if not project_dir.is_dir() or not (project_dir / ".git").exists():
        raise ResumeError(
            f"{project_dir} is not an existing Git checkout. --resume continues a scaffold that was already "
            "created and committed; run create-app without --resume to create one."
        )
    commit, branch = _committed_head(project_dir)
    template_dir = resolve_app_template_dir(req.template_dir)
    web = project_dir / "apps" / "web"
    return AppScaffoldResult(
        project_name=project_dir.name,
        project_dir=project_dir,
        mobile_app=(project_dir / "apps" / "mobile").is_dir(),
        db=(web / "db").is_dir() and (web / "scripts" / "migrate.mjs").is_file(),
        auth=(web / "lib" / "auth.ts").is_file(),
        skills=(project_dir / ".agents" / "skills").is_dir(),
        installed_deps=(project_dir / "node_modules").is_dir(),
        git_initialized=True,
        git_committed=True,
        reused_existing_git=True,
        template_dir=template_dir,
        git_commit=commit,
        git_branch=branch or None,
    )


__all__ = ["ResumeError", "resume_scaffold"]
