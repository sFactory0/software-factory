"""Resume a create-app run that stopped after scaffolding: push and register without regenerating files.

The first run materializes the App Template, installs its packages, commits the result, then creates and pushes the
GitHub repository. When GitHub creation or the push fails, no files need to change: `create-app --resume` verifies
the existing committed checkout, derives the adopted Factory Features from what is installed and present, and runs
the same GitHub and Project Store steps again. It never rewrites or commits project files.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from sandbox.app_scaffolder._contracts import AppScaffoldRequest, AppScaffoldResult
from sandbox.app_scaffolder._features import AdoptedFeature
from sandbox.app_scaffolder._release import inspect_template_release
from sandbox.app_scaffolder._template import DEFAULT_SANDBOX_TEMPLATE_DIR, resolve_app_template_dir
from sandbox.app_scaffolder._verification import AppTemplateVerification, verify_app_template_project
from sandbox.projects._registry import FeatureRegistry, load_registry
from sandbox.projects._sync import SyncError, installed_packages
from sandbox.projects._verify_features import present_features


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


def adopted_features(project_dir: Path, registry: FeatureRegistry) -> list[AdoptedFeature]:
    """The features the existing checkout proves it adopted, in registry order, at their installed versions."""
    try:
        packages, _ = installed_packages(project_dir, registry)
    except SyncError as exc:
        raise ResumeError(str(exc)) from None
    versions = {package.feature_id: package.version for package in packages}
    versions.update(present_features(registry, project_dir))
    if "web" not in versions:
        raise ResumeError(
            "No installed @repo/web package was found. Resume expects a scaffold created by create-app; "
            "run it again without --resume to create one."
        )
    return [
        AdoptedFeature(feature_id, versions[feature_id])
        for feature_id in registry.features
        if feature_id in versions
    ]


def resume_scaffold(
    req: AppScaffoldRequest, *, repo_root: Path | None = None
) -> tuple[AppScaffoldResult, AppTemplateVerification | None]:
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
    staged = template_dir.resolve() == DEFAULT_SANDBOX_TEMPLATE_DIR.resolve()
    release, release_error = inspect_template_release(template_dir, allow_staged_attestation=staged)
    registry = load_registry(template_dir)
    features = adopted_features(project_dir, registry)

    verification = None
    if release is not None:
        verification = verify_app_template_project(
            project_dir,
            dependencies_installed=(project_dir / "node_modules").is_dir(),
            committed=True,
            expected_commit=commit,
            registry=registry,
            require_registry_versions=False,
        )

    adopted = {feature.feature_id for feature in features}
    result = AppScaffoldResult(
        project_name=project_dir.name,
        project_dir=project_dir,
        mobile_app="mobile" in adopted,
        db="database" in adopted,
        auth="auth" in adopted,
        skills="agent-skills" in adopted,
        installed_deps=(project_dir / "node_modules").is_dir(),
        git_initialized=True,
        git_committed=True,
        reused_existing_git=True,
        template_dir=template_dir,
        template_release=release,
        template_release_error=release_error,
        git_commit=commit,
        git_branch=branch or None,
        features=tuple(features),
    )
    return result, verification


__all__ = ["ResumeError", "adopted_features", "resume_scaffold"]
