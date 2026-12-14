"""App Template project verification gates feature manifest recording."""

import subprocess
import json
from unittest.mock import patch

import pytest

from sandbox.app_scaffolder._verification import verify_app_template_project


def _completed(command, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


def _fake_run(commands, *, failing=(), head="a" * 40, dirty=""):
    """Answers by command so the test does not depend on execution order."""

    def run(command, **kwargs):
        commands.append(command)
        if tuple(command) in failing:
            return _completed(command, 1, "", f"broken {command[1]}")
        if command[:3] == ["git", "rev-parse", "--verify"]:
            return _completed(command, 0, head + "\n")
        if command[:2] == ["git", "status"]:
            return _completed(command, 0, dirty)
        return _completed(command)

    return run


def test_verification_requires_dependencies_before_running_project_checks(tmp_path):
    with patch("sandbox.app_scaffolder._verification.subprocess.run") as run:
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=False,
            committed=True,
            expected_commit="a" * 40,
        )
    assert not result.passed
    assert "dependency installation" in result.messages[0]
    run.assert_not_called()


def test_verification_runs_typecheck_then_build_and_requires_clean_unchanged_commit(
    tmp_path,
):
    commands = []
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=_fake_run(commands),
    ):
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
        )
    assert result.passed
    assert commands == [
        ["pnpm", "typecheck"],
        ["pnpm", "build"],
        ["git", "rev-parse", "--verify", "HEAD"],
        ["git", "status", "--porcelain"],
    ]
    assert result.messages == ("typecheck passed", "production build passed")


def test_failed_typecheck_skips_build(tmp_path):
    commands = []
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=_fake_run(commands, failing={("pnpm", "typecheck")}),
    ):
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
        )
    assert not result.passed
    assert "typecheck failed" in result.messages[-1]
    assert ["pnpm", "build"] not in commands


def test_failed_build_and_changed_head_prevent_verification(tmp_path):
    commands = []
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=_fake_run(commands, failing={("pnpm", "build")}),
    ):
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
        )
    assert not result.passed
    assert "production build failed" in result.messages[-1]

    commands = []
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=_fake_run(commands, head="b" * 40),
    ):
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
        )
    assert not result.passed
    assert "HEAD changed" in result.messages[-1]


def test_dirty_worktree_prevents_verification(tmp_path):
    commands = []
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=_fake_run(commands, dirty=" M apps/web/page.tsx\n"),
    ):
        result = verify_app_template_project(
            tmp_path,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
        )
    assert not result.passed
    assert "uncommitted changes" in result.messages[-1]


@pytest.mark.parametrize("field,value", [("name", "unrelated-package"), ("version", "0.9.0")])
def test_mismatched_installed_package_cannot_claim_the_selected_feature_version(tmp_path, app_template, field, value):
    from projects_support import install_scaffold_packages
    from sandbox.app_scaffolder import AppScaffoldRequest, scaffold_app
    from sandbox.projects._registry import load_registry

    template = app_template
    registry = load_registry(template)
    project = tmp_path / "my-app"
    scaffold_app(
        AppScaffoldRequest(
            project_name="my-app",
            project_dir=project,
            template_dir=template,
            db=False,
            auth=False,
            skills=False,
            install=False,
            git=False,
        )
    )
    install_scaffold_packages(project, registry, template)
    installed = project / "apps/web/node_modules/@repo/web/package.json"
    data = json.loads(installed.read_text())
    data[field] = value
    installed.write_text(json.dumps(data))
    with patch("sandbox.app_scaffolder._verification.subprocess.run") as run:
        result = verify_app_template_project(
            project,
            dependencies_installed=True,
            committed=True,
            expected_commit="a" * 40,
            registry=registry,
        )
    assert not result.passed
    assert "factory package could not be verified" in result.messages[-1]
    run.assert_not_called()
