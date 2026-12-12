"""Required App Template integration checks before recording a feature claim."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from sandbox.projects._registry import FeatureRegistry


@dataclass(frozen=True)
class AppTemplateVerification:
    passed: bool
    messages: tuple[str, ...]


def _run_check(project_dir: Path, label: str, command: list[str]) -> tuple[bool, str]:
    result = subprocess.run(command, cwd=str(project_dir), capture_output=True, text=True, check=False)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        tail = "\n".join(detail[-12:])
        return False, f"{label} failed (exit {result.returncode})" + (f":\n{tail}" if tail else ".")
    return True, f"{label} passed"


def verify_app_template_project(
    project_dir: Path,
    *,
    dependencies_installed: bool,
    committed: bool,
    expected_commit: str | None,
    registry: FeatureRegistry | None = None,
    require_registry_versions: bool = True,
) -> AppTemplateVerification:
    """Run project checks and require a clean committed revision.

    With a `registry`, the payload files must also match the installed packages' (ADR 0138, step 5). Creation
    requires every installed version to be the scaffold's selected registry version; resuming an older committed
    scaffold accepts an older released version and records the version it actually has.
    """
    messages: list[str] = []
    if not dependencies_installed:
        messages.append("dependency installation did not complete successfully")
        return AppTemplateVerification(False, tuple(messages))
    if not committed or not expected_commit:
        messages.append("the scaffolded project has no verified commit")
        return AppTemplateVerification(False, tuple(messages))

    if registry is not None:
        from sandbox.projects._sync import SyncError, sync_project
        from sandbox.projects._verify_features import select_targets
        from sandbox.projects._verify_report import VerifyFailure

        try:
            report = sync_project(project_dir, registry, check=True)

            # Check installed names, versions and dependency URLs rather than claiming the registry's
            # version when a different package happens to typecheck under the same alias.
            if report.skipped:
                messages.append("factory package could not be verified: " + "; ".join(report.skipped))
                return AppTemplateVerification(False, tuple(messages))
            targets = select_targets([], report.packages, registry, project_dir)
            if require_registry_versions:
                for target in targets:
                    if target.version != registry.features[target.feature_id].version:
                        messages.append(
                            f"{target.feature_id} installed version differs from the scaffold's selected version"
                        )
                        return AppTemplateVerification(False, tuple(messages))
            drift = report.differing
        except SyncError as exc:
            messages.append(f"payload files could not be compared with the installed packages: {exc}")
            return AppTemplateVerification(False, tuple(messages))
        except VerifyFailure as exc:
            messages.append(f"factory package could not be verified: {exc}")
            return AppTemplateVerification(False, tuple(messages))
        if drift:
            names = ", ".join(change.path for change in drift)
            messages.append(f"payload files differ from their package versions: {names}")
            return AppTemplateVerification(False, tuple(messages))
        messages.append("payload files match their package versions: passed")

    for label, command in (
        ("typecheck", ["pnpm", "typecheck"]),
        ("production build", ["pnpm", "build"]),
    ):
        passed, message = _run_check(project_dir, label, command)
        messages.append(message)
        if not passed:
            return AppTemplateVerification(False, tuple(messages))

    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if head.returncode or head.stdout.strip() != expected_commit:
        messages.append("project HEAD changed during verification")
        return AppTemplateVerification(False, tuple(messages))
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode or status.stdout.strip():
        messages.append("project has uncommitted changes after verification")
        return AppTemplateVerification(False, tuple(messages))
    return AppTemplateVerification(True, tuple(messages))
