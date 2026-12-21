"""The Environment Image workflow publishes exactly the reference the launchers pull (ADR 0201, ADR 0215)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "openshell-image.yml"
IMAGES = ROOT / ".github" / "workflows" / "images.yml"
ACTION = ROOT / ".github" / "actions" / "environment-image" / "action.yml"
DOCKERFILE = ROOT / "deployment-backend" / "Dockerfile"


def _workflow(path: Path = WORKFLOW) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(document: dict) -> dict:
    return document.get(True) or document.get("on")


def test_the_workflow_runs_only_by_hand_for_a_named_commit():
    triggers = _triggers(_workflow())
    assert set(triggers) == {"workflow_dispatch"}
    assert triggers["workflow_dispatch"]["inputs"]["commit"]["required"] is True


def test_every_published_variant_is_named_as_the_cli_reports():
    variants = _workflow()["jobs"]["publish"]["strategy"]["matrix"]["variant"]
    assert {variant["name"]: variant["layer"] for variant in variants} == {
        "default": "", "modal": "modal_tooling", "playwright": "",
    }
    # The Playwright companion image is its own repository and smoke-checked by launching Chromium (ADR 0231).
    assert {variant["name"]: variant["image"] for variant in variants} == {
        "default": "environment", "modal": "environment", "playwright": "playwright",
    }
    assert "uses: ./.github/actions/environment-image" in WORKFLOW.read_text(encoding="utf-8")


def test_the_playwright_variant_is_smoke_checked_by_launching_chromium():
    text = ACTION.read_text(encoding="utf-8")
    assert "inputs.image == 'playwright'" in text
    assert "chromium launched" in text
    assert "--image \"$IMAGE\"" in text


def test_the_shared_action_resolves_builds_and_publishes_the_reference_it_names():
    text = ACTION.read_text(encoding="utf-8")
    assert "modal-sandbox openshell reference" in text
    assert "modal-sandbox openshell context" in text
    assert "tags: ${{ steps.reference.outputs.ref }}" in text
    assert "scope=environment-${{ inputs.variant }}" in text


def test_a_published_tag_is_never_overwritten():
    text = ACTION.read_text(encoding="utf-8")
    assert "docker manifest inspect" in text
    assert "if: steps.existing.outputs.published != 'true'" in text


def test_the_image_is_pushed_directly_to_docker_hub_without_a_mirror():
    text = ACTION.read_text(encoding="utf-8")
    assert "registry: docker.io" in text
    assert "Build and push the environment image" in text
    assert "Mirror to Docker Hub" not in text
    assert "docker buildx imagetools create" not in text
    assert "dockerhub-username" in text and "dockerhub-token" in text


def test_the_container_images_workflow_builds_the_factory_stack_with_the_environment_variants():
    images = _workflow(IMAGES)
    stacks = _triggers(images)["workflow_dispatch"]["inputs"]["stack"]["options"]
    assert "factory" in stacks
    jobs = images["jobs"]
    for job in ("dashboard", "deployer", "deployment-backend", "environment"):
        assert "factory" in jobs[job]["if"], job
    environment = jobs["environment"]
    assert {entry["name"]: entry["layer"] for entry in environment["strategy"]["matrix"]["variant"]} == {
        "default": "", "modal": "modal_tooling",
    }
    assert any(step.get("uses") == "./.github/actions/environment-image" for step in environment["steps"])


def test_the_deployment_backend_images_are_built_with_their_revision():
    build = [step for step in _workflow(IMAGES)["jobs"]["deployment-backend"]["steps"]
             if step.get("uses", "").startswith("docker/build-push-action")][0]
    assert build["with"]["build-args"] == "FACTORY_REVISION=${{ inputs.commit }}"
    assert "ARG FACTORY_REVISION=unknown" in DOCKERFILE.read_text(encoding="utf-8")
