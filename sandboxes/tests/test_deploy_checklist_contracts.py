"""Keep the deployment runner SSH client-key preflight in the deploy skill and docs (#1162)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SKILL = ROOT / ".agents/skills/deploy-core-factory-stack/SKILL.md"
PREREQUISITES = ROOT / "docs/getting-started/prerequisites.md"
DEPLOYMENT_GUIDE = ROOT / "docs/guides/deployment-backend.md"

RUNNER_KEY_RULES = (
    "~/.ssh/modal-sandbox",
    "0600",
    "ssh_public_key",
    "sandboxes/shared/ssh-key.pub",
    "FACTORY_HOST_SSH_KEY",
    "operator-action credential blocker",
    "authorized_keys",
)


def test_deploy_preflight_checks_the_runner_ssh_client_key_read_only():
    skill = DEPLOY_SKILL.read_text(encoding="utf-8")
    preflight = skill.split("1. **Preflight.**", 1)[1].split("2. **Deploy Core Factory Stack.**", 1)[0]
    for phrase in (
        *RUNNER_KEY_RULES,
        "read-only SSH client-key diagnostic",
        "ssh-keygen -y -f ~/.ssh/modal-sandbox",
        "before deployment or launch",
        "never print, copy, generate, or store private key material",
        "ADR 0003",
        "ADR 0130",
    ):
        assert phrase in preflight, f"deploy preflight lost SSH client-key rule: {phrase}"


def test_sandbox_access_item_and_failure_classification_name_the_key_blocker():
    skill = DEPLOY_SKILL.read_text(encoding="utf-8")
    access = skill.split("2. **Sandbox access.**", 1)[1].split("## Failure classification", 1)[0]
    for phrase in (
        "step 1 SSH client-key preflight",
        "~/.ssh/modal-sandbox",
        "0600",
        "ssh_public_key",
        "sandboxes/shared/ssh-key.pub",
        "operator-action credential blocker",
        "authorized_keys",
    ):
        assert phrase in access, f"Sandbox access checklist lost SSH client-key preflight rule: {phrase}"
    classification = skill.split("## Failure classification", 1)[1].split("## Caller contract", 1)[0]
    for phrase in (
        "~/.ssh/modal-sandbox",
        "non-`0600`, or mismatched",
        "operator-action credential blocker",
        "ssh_public_key",
    ):
        assert phrase in classification, f"failure classification lost SSH client-key blocker: {phrase}"


@pytest.mark.parametrize("path", [PREREQUISITES, DEPLOYMENT_GUIDE], ids=["prerequisites", "deployment-guide"])
def test_deployment_docs_document_the_runner_ssh_client_key_prerequisite(path):
    text = path.read_text(encoding="utf-8")
    assert "Deployment runner SSH client key" in text
    for phrase in RUNNER_KEY_RULES:
        assert phrase in text, f"{path.relative_to(ROOT)} lost runner SSH client-key prerequisite: {phrase}"
    for phrase in ("generate, copy, or store private key material", "ADR 0003", "ADR 0130"):
        assert phrase in text, f"{path.relative_to(ROOT)} lost runner SSH client-key safeguard: {phrase}"
