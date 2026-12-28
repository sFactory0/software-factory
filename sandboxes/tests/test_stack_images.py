"""The stack image table validates itself and stays runnable where images.yml calls it (ADR 0148 decision 3)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from sandbox import stack_images as table
import pytest

pytestmark = pytest.mark.slow_sandbox

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_SCRIPT = ROOT / "sandboxes" / "sandbox" / "deployments" / "_artifacts.py"


def test_component_names_and_environment_variables_are_unique():
    names = [item.name for item in table.COMPONENTS]
    env_vars = [item.env_var for item in table.COMPONENTS if item.env_var]
    assert len(names) == len(set(names))
    assert len(env_vars) == len(set(env_vars))


def test_every_name_a_table_refers_to_is_a_declared_component():
    referenced = {
        *table.RELEASE_IMAGES,
        *table.ENVIRONMENT_COMPONENTS,
        *table.CORE_FACTORY_IMAGES,
        *table.LOCAL_FACTORY_PROMOTED_IMAGES,
        *(name for names in table.GHCR_STACKS.values() for name in names),
        *(name for names in table.CI_JOB_IMAGES.values() for name in names),
    }
    assert referenced <= set(table.COMPONENTS_BY_NAME)


def test_retired_deployment_stack_components_are_not_declared():
    assert not {"deployment-backend-api", "deployment-backend-worker", "vercel-deployer"} & set(table.COMPONENTS_BY_NAME)
    assert not {"deployment-backend", "core-deployment"} & set(table.CI_STACK_OPTIONS)


def test_built_images_declare_their_build_and_environments_declare_none():
    for item in table.COMPONENTS:
        if item.kind == "image":
            assert item.env_var and item.context and item.dockerfile and item.target, item.name
        elif item.kind == "environment":
            assert item.env_var is None and item.dockerfile is None and item.target is None, item.name


def test_ci_jobs_select_only_declared_stack_choices():
    selected = {stack for stacks in table.CI_JOB_STACKS.values() for stack in stacks}
    assert selected <= set(table.CI_STACK_OPTIONS)


def test_core_stacks_are_not_ghcr_resolution_stacks():
    assert not {"core-factory", "core-deployment"} & set(table.GHCR_STACKS)


def test_artifact_script_runs_with_the_standard_library_alone(tmp_path):
    # images.yml runs this file before any install. -S leaves site-packages out, so a passing run proves that the
    # script and the table import nothing outside the standard library.
    (tmp_path / "pyproject.toml").write_text("name = 'x'\n", encoding="utf-8")
    (tmp_path / "readme.md").write_text("readme\n", encoding="utf-8")
    (tmp_path / "sandboxes").mkdir()
    (tmp_path / "sandboxes" / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-S", str(ARTIFACT_SCRIPT), "tag", "--root", str(tmp_path), "--component", "factory-backend"],
        capture_output=True, text=True, timeout=120, check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("input-")
