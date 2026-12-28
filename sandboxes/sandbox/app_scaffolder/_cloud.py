"""Optional factory cloud wiring for GitHub and a direct Hosted App deployment."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sandbox.app_scaffolder._contracts import AppScaffoldResult, CloudWiringOptions
from sandbox.app_scaffolder._github import (
    GitHubPushResult,
    ensure_github_repo_and_push_details,
    resolve_repo_owner_and_name,
)
from sandbox.config import resolve_factory_credentials, resolve_factory_root
from sandbox.env_store import resolve_gh_org, resolve_gh_token


@dataclass
class CloudWiringResult:
    """Summary of cloud resources created and wired for a scaffolded application."""

    github_repo: str | None = None
    deploy_result: Any = None
    github_repo_created: bool = False


def wire_cloud_resources(
    project_name: str,
    project_dir: Path,
    options: CloudWiringOptions,
    *,
    scaffold_result: AppScaffoldResult | None = None,
    repo_root: Path | None = None,
    github_fn: Any = None,
    deploy_fn: Any = None,
    resuming: bool = False,
) -> CloudWiringResult:
    """Push the generated repository to GitHub and optionally deploy it to the Factory Host."""
    del scaffold_result, resuming
    if options.deploy and not options.github:
        raise ValueError("--deploy requires --github so the repository is pushed before deployment.")

    result = CloudWiringResult()
    if not options.github:
        return result

    resolve_factory_credentials(repo_root=repo_root or resolve_factory_root(), mutate_environ=True)
    gh_token = resolve_gh_token()
    default_org = resolve_gh_org()
    owner, bare_repo = resolve_repo_owner_and_name(project_name, options.repo_name, default_org)
    target_repo = f"{owner}/{bare_repo}" if owner else bare_repo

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
            else GitHubPushResult(str(injected), False, None, None, None, None)
        )
    result.github_repo = pushed.full_name
    result.github_repo_created = pushed.created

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
