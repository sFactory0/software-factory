"""Declared Core Factory and Core Deployment artifact scopes and image workflow stacks."""

from __future__ import annotations

from pathlib import Path

import pytest

from sandbox.deployments._artifacts import core_deployment_plan, core_factory_plan

pytestmark = pytest.mark.slow_sandbox


PLAN = {
    "version": 1, "owner": "Acme", "repo": "software-factory", "commit": "a" * 40,
    "components": {
        name: {"name": name} for name in (
            "factory-backend", "automation-worker", "automation-runtime", "dashboard-web",
            "environment-default", "environment-modal", "deployment-backend-api",
            "deployment-backend-worker", "resources-web", "t3-host", "testing-runner",
        )
    },
    "groups": {
        "factory-backend": "1", "vercel-dashboard": "3",
        "deployment-backend": "4", "vercel-deployer": "6",
    },
    "markers": {
        "FACTORY_BACKEND_FINGERPRINT": "1",
        "FACTORY_DASHBOARD_VERCEL_FINGERPRINT": "3", "DEPLOYMENT_BACKEND_FINGERPRINT": "4",
        "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": "6",
    },
}


def test_core_factory_plan_has_only_factory_images_and_environment_variants():
    scoped = core_factory_plan(PLAN)
    # dashboard-web stays published for the Installed Local Factory but is no longer a Core Factory Stack gate (ADR 0215).
    assert set(scoped["components"]) == {
        "factory-backend", "environment-default", "environment-modal",
    }
    assert set(scoped["markers"]) == {
        "FACTORY_BACKEND_FINGERPRINT", "FACTORY_DASHBOARD_VERCEL_FINGERPRINT",
    }
    assert "deployment-backend-api" not in scoped["components"]
    assert "factory-dashboard-web" not in scoped["groups"]


def test_core_deployment_plan_has_only_deployment_images_and_markers():
    scoped = core_deployment_plan(PLAN)
    assert set(scoped["components"]) == {
        "deployment-backend-api", "deployment-backend-worker",
    }
    assert set(scoped["markers"]) == {
        "DEPLOYMENT_BACKEND_FINGERPRINT", "FACTORY_DEPLOYER_VERCEL_FINGERPRINT",
    }
    assert "deployment-dashboard-fallback" not in scoped["groups"]


def test_images_workflow_declares_both_scoped_stacks():
    import yaml

    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / ".github/workflows/images.yml").read_text(encoding="utf-8"))
    options = workflow[True]["workflow_dispatch"]["inputs"]["stack"]["options"]
    assert "core-factory" in options and "core-deployment" in options
    assert workflow["jobs"]["core-factory"]["if"] == "${{ inputs.stack == 'core-factory' }}"
    assert "core-factory" in workflow["jobs"]["environment"]["if"]
    assert "deployer" not in workflow["jobs"] and "deployer" not in options
    assert "core-deployment" in workflow["jobs"]["deployment-backend"]["if"]
    matrix = workflow["jobs"]["core-factory"]["strategy"]["matrix"]["include"]
    assert {item["name"] for item in matrix} == {"factory-backend"}


def test_environment_details_resolves_the_shared_published_repository():
    from sandbox.deployments._artifacts import environment_details

    root = Path(__file__).resolve().parents[2]
    fingerprint, tag, repository = environment_details(root, "environment-default")

    assert len(fingerprint) == 64
    assert tag == f"env-{fingerprint}"
    assert repository == "docker.io/youngmahesh/software-factory-environment"


def test_artifact_plan_references_the_published_component_image_names_once():
    from sandbox.deployments._artifacts import artifact_plan

    plan = artifact_plan(Path(__file__).resolve().parents[2], owner="sFactory0", repo="software-factory")
    for name in ("factory-backend", "dashboard-web", "deployment-backend-api", "deployment-backend-worker"):
        reference = plan["components"][name]["reference"]
        assert reference.startswith(f"ghcr.io/sfactory0/software-factory-{name}:input-")
        assert "/software-factory-software-factory-" not in reference
    # deployer-web is retired: no image component, but the Vercel Deployment Dashboard marker is still computed.
    assert "deployer-web" not in plan["components"]
    assert len(plan["groups"]["vercel-deployer"]) == 64
    assert len(plan["groups"]["vercel-dashboard"]) == 64
