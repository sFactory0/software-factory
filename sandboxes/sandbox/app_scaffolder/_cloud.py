"""Optional factory cloud wiring for GitHub, Resource Plane, Central Config Store, and deployments."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sandbox.app_scaffolder._contracts import AppScaffoldResult, CloudWiringOptions
from sandbox.app_scaffolder._github import (
    GitHubPushResult,
    ensure_github_repo_and_push_details,
    resolve_repo_owner_and_name,
)
from sandbox.app_scaffolder._verification import AppTemplateVerification
from sandbox.config import resolve_factory_credentials, resolve_factory_root
from sandbox.env_store import resolve_gh_token
from sandbox.projects import (
    InventoryReceiptStore,
    ProjectManifestStore,
    record_scaffold_project,
)
from sandbox.projects._provision import ProvisionReport, provision_project
from sandbox.projects._registry import FeatureRegistry, load_registry
from sandbox.projects._verify_features import missing_markers

_PENDING_FEATURES = frozenset({"database", "auth", "object-storage"})


@dataclass
class CloudWiringResult:
    """Summary of cloud resources created and wired for a scaffolded application."""

    github_repo: str | None = None
    provision_report: ProvisionReport | None = None
    deploy_result: Any = None
    github_repo_created: bool = False
    recorded_features: tuple[str, ...] = ()
    pending_features: tuple[str, ...] = ()
    inventory_notice: str | None = None
    project_registered: bool = False
    inventory_receipt_id: str | None = None
    inventory_message: str | None = None


def _recordable_entries(
    scaffold_result: AppScaffoldResult | None,
    verification: AppTemplateVerification | None,
    pushed: GitHubPushResult,
    project_dir: Path,
) -> dict[str, dict[str, str]] | None:
    """The manifest entries the pushed revision can claim, or None when any proof is missing."""
    release = scaffold_result.template_release if scaffold_result else None
    adopted = {item.feature_id: item.version for item in scaffold_result.features} if scaffold_result else {}
    registry = _registry_for(scaffold_result)
    if registry is None:
        return None
    if not (
        verification is not None
        and verification.passed
        and release is not None
        and adopted
        and pushed.project_commit
        and pushed.project_commit == pushed.default_branch_commit
        and pushed.branch
        and pushed.branch == pushed.default_branch
    ):
        return None
    return {
        feature_id: {"version": version, "verified_commit": pushed.project_commit}
        for feature_id, version in adopted.items()
        if feature_id not in _PENDING_FEATURES
        and (feature_id not in registry.features
             or not registry.features[feature_id].markers
             or not missing_markers(project_dir, registry.features[feature_id]))
    }


def _registry_for(scaffold_result: AppScaffoldResult | None) -> FeatureRegistry | None:
    try:
        return load_registry(scaffold_result.template_dir if scaffold_result else None)
    except (FileNotFoundError, ValueError):
        return None


def wire_cloud_resources(
    project_name: str,
    project_dir: Path,
    options: CloudWiringOptions,
    *,
    scaffold_result: AppScaffoldResult | None = None,
    verification: AppTemplateVerification | None = None,
    repo_root: Path | None = None,
    provision_project_fn: Any = None,
    github_fn: Any = None,
    deploy_fn: Any = None,
    manifest_store: ProjectManifestStore | None = None,
    receipt_store: InventoryReceiptStore | None = None,
    inventory_pending_fn: Any = None,
    resuming: bool = False,
) -> CloudWiringResult:
    """Executes requested cloud provisioning steps after local App Template scaffolding."""
    if options.deploy and not options.github:
        raise ValueError("--deploy requires --github so the repository is pushed before deployment.")
    if (options.provision_db or options.provision_s3) and not options.github:
        raise ValueError("--provision-db and --provision-s3 require --github to connect the project first.")

    creds = resolve_factory_credentials(repo_root=repo_root or resolve_factory_root(), mutate_environ=True)
    gh_token = os.environ.get("GH_TOKEN") or creds.gh_token or resolve_gh_token()
    default_org = os.environ.get("GH_ORG_NAME") or creds.gh_org_name
    result = CloudWiringResult()
    owner, bare_repo = resolve_repo_owner_and_name(project_name, options.repo_name, default_org)
    target_repo = f"{owner}/{bare_repo}" if owner else bare_repo

    if options.github:
        if github_fn is None:
            pushed = ensure_github_repo_and_push_details(
                project_dir,
                owner,
                bare_repo,
                public=options.public_repo,
                gh_token=gh_token,
            )
        else:
            injected = github_fn(
                project_dir,
                owner,
                bare_repo,
                public=options.public_repo,
                gh_token=gh_token,
            )
            pushed = (
                injected
                if isinstance(injected, GitHubPushResult)
                else GitHubPushResult(
                    str(injected),
                    False,
                    None,
                    None,
                    None,
                    None,
                )
            )
        result.github_repo = pushed.full_name
        result.github_repo_created = pushed.created
        # A build cannot prove a staging connection (ADR 0135). Auth depends on the database,
        # so both stay pending until the operator runs the deploy-and-health verification gate.
        result.pending_features = tuple(
            feature.feature_id
            for feature in (scaffold_result.features if scaffold_result else ())
            if feature.feature_id in _PENDING_FEATURES
        )
        entries = _recordable_entries(scaffold_result, verification, pushed, project_dir)
        inventory = record_scaffold_project(
            owner=owner,
            config_owner=default_org or owner,
            token=gh_token or "",
            repo=bare_repo,
            created=pushed.created or resuming,
            feature_entries=entries,
            project_commit=pushed.project_commit,
            default_branch=pushed.default_branch,
            manifest_store=manifest_store,
            receipt_store=receipt_store,
        )
        result.project_registered = inventory.registered
        result.recorded_features = inventory.recorded_features
        result.inventory_notice = inventory.notice
        result.inventory_receipt_id = inventory.receipt_id
        result.inventory_message = inventory.skipped_reason
        if result.inventory_receipt_id and inventory_pending_fn:
            inventory_pending_fn(result.inventory_receipt_id)

    features = [
        feature
        for enabled, feature in (
            (options.provision_db, "database"),
            (options.provision_s3, "object-storage"),
        )
        if enabled
    ]
    if features:
        if not result.project_registered:
            raise ValueError("Resource Plane provisioning requires a GitHub repository that was pushed and connected.")
        provision = provision_project_fn or provision_project
        result.provision_report = provision(
            bare_repo,
            features,
            owner=default_org or owner or "",
            token=gh_token or "",
        )

    if options.deploy:
        from sandbox.app_deploy import AppDeployRequest, deploy_app

        deploy_impl = deploy_fn or deploy_app
        deploy_req = AppDeployRequest(
            repo=target_repo,
            subdomain=options.subdomain,
            base_domain=options.base_domain,
            skip_migrate=options.skip_migrate,
        )
        result.deploy_result = deploy_impl(deploy_req, repo_root=repo_root)

    return result
