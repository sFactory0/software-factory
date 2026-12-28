"""The workflow YAML stays literal; these tests hold it to the stack image table (ADR 0148 decision 2).

The Official Release set is checked against the table in test_github_workflows.py, where the published manifest's
pinned set is already compared with it.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from sandbox import stack_images as table
import pytest

pytestmark = pytest.mark.slow_sandbox

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
BUILD_ACTION = "docker/build-push-action"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    return workflow.get(True) or workflow.get("on") or {}


def _resolve(value: object, item: dict) -> str:
    match = re.fullmatch(r"\$\{\{ matrix\.([a-z]+) \}\}", str(value))
    return str(item[match.group(1)]) if match else str(value)


def _built(job: dict) -> set[tuple[str, str, str, str]]:
    """(component, context, Dockerfile, target) per image the job builds, with matrix references resolved."""
    matrix = job.get("strategy", {}).get("matrix", {}).get("include") or [{}]
    build = next(step for step in job["steps"] if str(step.get("uses", "")).startswith(BUILD_ACTION))
    artifact = next(step for step in job["steps"] if step.get("id") == "artifact")
    return {
        (
            _resolve(artifact["env"]["COMPONENT"], item),
            *(_resolve(build["with"][key], item) for key in ("context", "file", "target")),
        )
        for item in matrix
    }


def test_images_workflow_offers_the_table_stack_choices():
    options = _triggers(_workflow("images.yml"))["workflow_dispatch"]["inputs"]["stack"]["options"]
    assert set(options) == set(table.CI_STACK_OPTIONS)


def test_images_workflow_jobs_are_the_jobs_the_table_declares():
    jobs = _workflow("images.yml")["jobs"]
    assert set(jobs) == set(table.CI_JOB_STACKS)
    built_jobs = {
        name for name, job in jobs.items()
        if any(str(step.get("uses", "")).startswith(BUILD_ACTION) for step in job.get("steps", []))
    }
    assert built_jobs == set(table.CI_JOB_IMAGES)


def test_each_images_job_runs_for_the_stacks_the_table_selects():
    jobs = _workflow("images.yml")["jobs"]
    for job, stacks in table.CI_JOB_STACKS.items():
        selected = set(re.findall(r"inputs\.stack == '([a-z-]+)'", jobs[job]["if"]))
        assert selected == set(stacks), job


def test_each_build_job_builds_the_table_images_with_their_declared_build_inputs():
    jobs = _workflow("images.yml")["jobs"]
    for job, names in table.CI_JOB_IMAGES.items():
        expected = {
            (name, table.COMPONENTS_BY_NAME[name].context,
             table.COMPONENTS_BY_NAME[name].dockerfile, table.COMPONENTS_BY_NAME[name].target)
            for name in names
        }
        assert _built(jobs[job]) == expected, job


def test_environment_job_builds_the_two_table_environment_variants():
    variants = _workflow("images.yml")["jobs"]["environment"]["strategy"]["matrix"]["variant"]
    assert {f"environment-{variant['name']}" for variant in variants} == set(table.ENVIRONMENT_COMPONENTS)


def test_local_factory_promotion_matrix_is_the_table_set():
    workflow = _workflow("images-release.yml")
    matrix = workflow["jobs"]["promote"]["strategy"]["matrix"]["image"]
    assert set(matrix) == set(table.LOCAL_FACTORY_PROMOTED_IMAGES)
    run = "\n".join(step.get("run", "") for step in workflow["jobs"]["promote"]["steps"])
    assert 'package="software-factory-${IMAGE}"' in run
    assert all(table.COMPONENTS_BY_NAME[name].package == f"software-factory-{name}" for name in matrix)
