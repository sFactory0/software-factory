"""Factory Project membership and post-scaffold feature recording workflows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sandbox.config_store import CentralConfigStore, ConfigStoreError
from sandbox.projects._manifest import (
    FeatureConflictError,
    ProjectManifestError,
    ProjectManifestStore,
)
from sandbox.projects._receipts import InventoryReceipt, InventoryReceiptStore


@dataclass(frozen=True)
class ScaffoldInventoryResult:
    registered: bool = False
    recorded_feature: str | None = None
    receipt_id: str | None = None
    skipped_reason: str | None = None


def record_scaffold_project(
    *, owner: str, config_owner: str, token: str, repo: str, created: bool,
    feature_entry: dict[str, Any] | None, project_commit: str | None, default_branch: str | None,
    manifest_store: ProjectManifestStore | None = None,
    receipt_store: InventoryReceiptStore | None = None,
) -> ScaffoldInventoryResult:
    """Enroll a newly created repo and record App Template only after verification."""
    if owner.lower() != config_owner.lower():
        return ScaffoldInventoryResult(skipped_reason="Automatic Factory Project inventory is scoped to GH_ORG_NAME.")
    if not created and feature_entry is None:
        return ScaffoldInventoryResult(
            skipped_reason=(
                "App Template was not recorded because release identity, verification, or default-branch checks failed. "
                "Connect the repository first if it is not already a Factory Project."
            ),
        )

    manifests = manifest_store or ProjectManifestStore(CentralConfigStore(config_owner, token))
    receipts = receipt_store or InventoryReceiptStore()
    existing_file = None
    expected_feature = None
    try:
        existing_file, current = manifests.read(repo)
        if existing_file and current:
            expected_feature = current.features.get("app-template")
        if not created and existing_file is None:
            return ScaffoldInventoryResult(skipped_reason="Repository is not connected; run projects connect first.")
        if created:
            initial = ("app-template", feature_entry) if feature_entry else None
            manifests.register(repo, initial_feature=initial)
            return ScaffoldInventoryResult(
                registered=True, recorded_feature="app-template" if feature_entry else None,
            )
        if feature_entry is None:
            return ScaffoldInventoryResult(registered=True, skipped_reason="App Template verification did not pass.")
        manifests.set_feature(repo, "app-template", feature_entry, expected_value=expected_feature)
        return ScaffoldInventoryResult(registered=True, recorded_feature="app-template")
    except FeatureConflictError as exc:
        return ScaffoldInventoryResult(registered=bool(existing_file), skipped_reason=str(exc))
    except (ConfigStoreError, ProjectManifestError, OSError) as exc:
        receipt = InventoryReceipt.create(
            owner=config_owner,
            repo=repo,
            feature_id="app-template" if feature_entry else None,
            entry=feature_entry,
            expected_feature=expected_feature,
            project_commit=project_commit if feature_entry else None,
            default_branch=default_branch if feature_entry else None,
        )
        receipts.save(receipt)
        return ScaffoldInventoryResult(
            registered=bool(existing_file),
            receipt_id=receipt.receipt_id,
            skipped_reason=f"Central Config Store update failed: {exc}",
        )
