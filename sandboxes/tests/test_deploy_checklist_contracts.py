"""Keep the host-managed sandbox SSH key deployment preflight in the deploy skill and docs."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SKILL = ROOT / ".agents/skills/deploy-core-factory-stack/SKILL.md"
PREREQUISITES = ROOT / "docs/getting-started/prerequisites.md"
DEPLOYMENT_GUIDE = ROOT / "docs/guides/deployment-backend.md"


def test_deploy_preflight_checks_the_host_managed_key_read_only():
    skill = DEPLOY_SKILL.read_text(encoding="utf-8")
    preflight = skill.split("1. **Preflight.**", 1)[1].split("2. **Deploy Core Factory Stack.**", 1)[0]
    for phrase in (
        "FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data modal-sandbox sandbox-ssh --check --allow-missing",
        "`managed` passes",
        "`missing` is allowed before the first deployment",
        "generates the initial key pair on startup",
        "`legacy`",
        "Rotate SSH key",
        "FACTORY_HOST_SSH_KEY",
        "never edit a sandbox's `authorized_keys`",
        "temporary `0600` file",
        "ADR 0261",
    ):
        assert phrase in preflight, f"deploy preflight lost host-managed key rule: {phrase}"
    assert "sandboxes/shared/ssh-key.pub" not in skill


def test_sandbox_access_and_failure_classification_use_the_host_helper():
    skill = DEPLOY_SKILL.read_text(encoding="utf-8")
    access = skill.split("2. **Sandbox access.**", 1)[1].split("## Failure classification", 1)[0]
    for phrase in (
        "Factory Host helper",
        "step 1 host-managed key check reports `managed`",
        "`legacy` key is an operator-action blocker",
        "Rotate SSH key",
        "FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data modal-sandbox sandbox-ssh --host",
        "temporary `0600` file",
        "deletes it",
        "runner needs no `~/.ssh/modal-sandbox` file",
    ):
        assert phrase in access, f"Sandbox access checklist lost host-helper rule: {phrase}"
    classification = skill.split("## Failure classification", 1)[1].split("## Caller contract", 1)[0]
    for phrase in (
        "`legacy` Host Defaults sandbox SSH public key",
        "no generated host-managed key pair",
        "Rotate SSH key",
    ):
        assert phrase in classification, f"failure classification lost host-managed key blocker: {phrase}"


@pytest.mark.parametrize("path", [PREREQUISITES, DEPLOYMENT_GUIDE], ids=["prerequisites", "deployment-guide"])
def test_deployment_docs_document_the_host_managed_key_helper(path):
    text = path.read_text(encoding="utf-8")
    for phrase in (
        "Factory Settings → Host Defaults",
        "Rotate SSH key",
        "modal-sandbox sandbox-ssh",
        "temporary `0600`",
        "FACTORY_HOST_SSH_KEY",
        "authorized_keys",
        "ADR 0261",
        "no repository key",
    ):
        assert phrase in text, f"{path.relative_to(ROOT)} lost host-managed key prerequisite: {phrase}"
    assert "sandboxes/shared/ssh-key.pub" not in text
