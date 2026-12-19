"""This repository's GitHub workflows are manual-dispatch only (ADR 0179)."""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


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
    assert set(images) == {"factory-backend", "dashboard-web", "automation-worker"}
    run = "\n".join(step.get("run", "") for step in workflow["jobs"]["promote"]["steps"])
    assert "sha-${COMMIT}" in run
    assert "}:${VERSION}" in run
    assert ":latest" in run
    assert "docker buildx imagetools create" in run
    assert "build-push-action" not in path.read_text(encoding="utf-8")
