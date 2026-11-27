"""App Template project verification gates feature manifest recording."""

import subprocess
from unittest.mock import patch

from sandbox.app_scaffolder._verification import verify_app_template_project


def test_verification_requires_dependencies_before_running_project_checks(tmp_path):
    with patch("sandbox.app_scaffolder._verification.subprocess.run") as run:
        result = verify_app_template_project(
            tmp_path, dependencies_installed=False, committed=True, expected_commit="a" * 40,
        )
    assert not result.passed
    assert "dependency installation" in result.messages[0]
    run.assert_not_called()


def test_verification_runs_typecheck_build_and_requires_clean_unchanged_commit(tmp_path):
    results = [
        subprocess.CompletedProcess([], 0, "", ""),
        subprocess.CompletedProcess([], 0, "", ""),
        subprocess.CompletedProcess([], 0, "a" * 40 + "\n", ""),
        subprocess.CompletedProcess([], 0, "", ""),
    ]
    with patch("sandbox.app_scaffolder._verification.subprocess.run", side_effect=results) as run:
        result = verify_app_template_project(
            tmp_path, dependencies_installed=True, committed=True, expected_commit="a" * 40,
        )
    assert result.passed
    assert [call.args[0] for call in run.call_args_list[:2]] == [["pnpm", "typecheck"], ["pnpm", "build"]]
    assert result.messages == ("typecheck passed", "production build passed")


def test_failed_build_and_changed_head_prevent_verification(tmp_path):
    failure = subprocess.CompletedProcess([], 1, "", "broken build")
    with patch(
        "sandbox.app_scaffolder._verification.subprocess.run",
        side_effect=[subprocess.CompletedProcess([], 0, "", ""), failure],
    ):
        result = verify_app_template_project(
            tmp_path, dependencies_installed=True, committed=True, expected_commit="a" * 40,
        )
    assert not result.passed
    assert "production build failed" in result.messages[-1]

    results = [
        subprocess.CompletedProcess([], 0, "", ""),
        subprocess.CompletedProcess([], 0, "", ""),
        subprocess.CompletedProcess([], 0, "b" * 40 + "\n", ""),
    ]
    with patch("sandbox.app_scaffolder._verification.subprocess.run", side_effect=results):
        result = verify_app_template_project(
            tmp_path, dependencies_installed=True, committed=True, expected_commit="a" * 40,
        )
    assert not result.passed
    assert "HEAD changed" in result.messages[-1]
