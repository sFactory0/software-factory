"""This repository's GitHub workflows are manual-dispatch only (ADR 0179)."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from sandbox import stack_images
from sandbox.release_channel import REQUIRED_RELEASE_IMAGES

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
# ADR 0215, ADR 0221 and ADR 0247 amendments: the Official Release manifest carries exactly these five components.
# The stack image table declares the set; the pinned literal in test_stack_image_characterization.py guards its contents.
OFFICIAL_RELEASE_IMAGES = frozenset(stack_images.OFFICIAL_RELEASE_IMAGES)


def _triggers(path: Path) -> dict:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    triggers = workflow.get(True) or workflow.get("on")
    if isinstance(triggers, str):
        return {triggers: None}
    return triggers or {}


def test_every_workflow_is_manual_dispatch_only() -> None:
    paths = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    assert paths, "expected at least one workflow"
    for path in paths:
        assert set(_triggers(path)) == {"workflow_dispatch"}, (
            f"{path.name} has an automatic trigger; every workflow must use only "
            "workflow_dispatch (ADR 0179)"
        )


def test_the_release_workflow_takes_the_tag_as_an_input() -> None:
    triggers = _triggers(WORKFLOWS / "app-template-release.yml")
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"tag"}
    assert inputs["tag"]["required"] is True


def test_the_local_factory_image_release_promotes_sha_tags_without_rebuilding() -> None:
    path = WORKFLOWS / "images-release.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    triggers = _triggers(path)
    assert set(triggers) == {"workflow_dispatch"}
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"commit", "version", "latest", "require_public"}
    assert inputs["commit"]["required"] is True
    assert inputs["version"]["required"] is True
    assert inputs["latest"]["type"] == "boolean"
    assert inputs["require_public"]["type"] == "boolean"
    assert inputs["latest"]["default"] is True
    assert inputs["require_public"]["default"] is True

    assert workflow["permissions"]["packages"] == "write"
    images = workflow["jobs"]["promote"]["strategy"]["matrix"]["image"]
    assert set(images) == {"factory-backend", "dashboard-web"}
    run = "\n".join(step.get("run", "") for step in workflow["jobs"]["promote"]["steps"])
    assert "sha-${COMMIT}" in run
    assert "}:${VERSION}" in run
    assert ":latest" in run
    assert "docker buildx imagetools create" in run
    assert "build-push-action" not in path.read_text(encoding="utf-8")


def test_the_official_release_manifest_is_the_five_image_set() -> None:
    assert len(OFFICIAL_RELEASE_IMAGES) == 5
    assert set(REQUIRED_RELEASE_IMAGES) == OFFICIAL_RELEASE_IMAGES


def test_the_official_release_workflow_checks_the_pinned_image_set() -> None:
    workflow = yaml.safe_load((WORKFLOWS / "official-release.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["publish"]["steps"]
    run = next(
        step["run"]
        for step in steps
        if step.get("name") == "Verify anonymous public access to the release manifest"
    )
    script = run.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    body = ast.parse(script).body
    pinned = [
        ast.literal_eval(node.value)
        for node in body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "expected"
    ]
    assert len(pinned) == 1, "the verification step must pin one expected image set"
    assert set(pinned[0]) == OFFICIAL_RELEASE_IMAGES, (
        "the workflow's pinned image set must equal the five-image Official Release set (ADR 0215, ADR 0221, ADR 0247)"
    )
    assert any(
        isinstance(node, ast.Assert) and "expected" in ast.unparse(node.test) for node in body
    ), "the verification step must assert the published manifest against the expected set"
