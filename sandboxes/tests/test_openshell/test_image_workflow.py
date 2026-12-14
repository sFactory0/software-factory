"""The Environment Image workflow publishes exactly the reference the launchers pull (ADR 0201)."""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "openshell-image.yml"


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_the_workflow_runs_only_by_hand_for_a_named_commit():
    document = _workflow()
    triggers = document.get(True) or document.get("on")
    assert set(triggers) == {"workflow_dispatch"}
    assert triggers["workflow_dispatch"]["inputs"]["commit"]["required"] is True


def test_both_launch_variants_are_published_under_the_names_the_cli_reports():
    variants = _workflow()["jobs"]["publish"]["strategy"]["matrix"]["variant"]
    assert {variant["name"]: variant["layer"] for variant in variants} == {"default": "", "modal": "modal_tooling"}

    text = WORKFLOW.read_text(encoding="utf-8")
    assert "modal-sandbox openshell reference" in text
    assert "modal-sandbox openshell context" in text
    assert "tags: ${{ steps.reference.outputs.ref }}" in text
    assert "scope=environment-" in text


def test_a_published_tag_is_never_overwritten():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "docker manifest inspect" in text
    assert "if: steps.existing.outputs.published != 'true'" in text


def test_the_same_image_is_mirrored_to_docker_hub_for_docker_cloud():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "Mirror to Docker Hub" in text
    assert "docker buildx imagetools create" in text
    assert "docker.io/$DOCKERHUB_USERNAME/software-factory-environment" in text
    assert "DOCKERHUB_TOKEN" in text
