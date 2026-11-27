"""Optional factory cloud wiring for GitHub, Resource Plane, Central Config Store, and Modal sandboxes."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sandbox.app_scaffolder._template import CloudWiringOptions
from sandbox.caddy_wildcard._rendering import resolve_default_resource_plane_domain
from sandbox.config import resolve_factory_credentials, resolve_factory_root
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.db_host import DatabaseConnectionInfo, create_database_connection
from sandbox.db_host_client import update_env_file
from sandbox.env_store import resolve_gh_token
from sandbox.env_store_push import push_repo_env
from sandbox.launcher import launch_sandbox
from sandbox.projects import (
    InventoryReceiptStore,
    ProjectManifestStore,
    record_scaffold_project,
)
from sandbox.s3_host import S3BucketInfo, create_s3_bucket, write_s3_env_vars


@dataclass
class CloudWiringResult:
    """Summary of cloud resources created and wired for a scaffolded application."""

    github_repo: str | None = None
    database_info: DatabaseConnectionInfo | None = None
    s3_info: S3BucketInfo | None = None
    vault_pushed: bool = False
    launch_response: LaunchResponse | None = None
    deploy_result: Any = None
    github_repo_created: bool = False
    template_recorded: bool = False
    project_registered: bool = False
    inventory_receipt_id: str | None = None
    inventory_message: str | None = None


@dataclass(frozen=True)
class GitHubPushResult:
    full_name: str
    created: bool
    branch: str | None
    default_branch: str | None
    project_commit: str | None
    default_branch_commit: str | None


def sanitize_db_name(project_name: str) -> str:
    """Derives a safe PostgreSQL database identifier from project_name."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", project_name.strip().lower()).strip("_") or "app_db"
    if cleaned[0].isdigit():
        cleaned = f"app_{cleaned}"
    return cleaned[:48]


def sanitize_bucket_name(project_name: str) -> str:
    """Derives a valid S3 bucket name (3-63 lowercase chars/hyphens) from project_name."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", project_name.strip().lower()).strip("-") or "app-storage"
    if len(cleaned) < 3:
        cleaned = f"{cleaned}-app"[:63].strip("-")
    return cleaned[:63].strip("-")


def _github_api_request(
    method: str,
    api_path: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Performs an authenticated GitHub REST API request returning (status_code, json_body)."""
    url = f"https://api.github.com{api_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "software-factory-create-app",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"message": raw}
        return exc.code, body


def _resolve_repo_owner_and_name(
    project_name: str,
    repo_name: str | None,
    org_name: str | None,
    default_org: str | None,
) -> tuple[str, str]:
    """Resolves (owner, bare_repo_name) for GitHub and Central Config Store operations."""
    raw = (repo_name or project_name).strip().rstrip("/")
    if "/" in raw:
        owner, bare = raw.split("/", 1)
        return owner, bare
    owner = (org_name or default_org or "").strip()
    if not owner:
        raise ValueError(
            "GitHub organization/owner not set. Configure GH_ORG_NAME in .env or pass --repo owner/name."
        )
    return owner, raw


def _push_git_branch(project_dir: Path, remote_url: str, token: str, *, target_branch: str | None = None) -> None:
    """Sets clean HTTPS origin remote and pushes current branch using ephemeral auth header."""
    existing = subprocess.run(
        ["git", "-C", str(project_dir), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        check=False,
    )
    if existing.returncode == 0:
        subprocess.run(["git", "-C", str(project_dir), "remote", "set-url", "origin", remote_url], check=True)
    else:
        subprocess.run(["git", "-C", str(project_dir), "remote", "add", "origin", remote_url], check=True)

    head_check = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if head_check.returncode != 0:
        raise RuntimeError(
            "Cannot push to GitHub because no commit exists yet. Configure Git user.name and user.email first."
        )

    basic_token = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    branch_ref = f"HEAD:refs/heads/{target_branch}" if target_branch else "HEAD"
    push_cmd = [
        "git",
        "-C",
        str(project_dir),
        "-c",
        "credential.helper=",
        "-c",
        f"http.https://github.com/.extraheader=AUTHORIZATION: basic {basic_token}",
        "push",
        "-u",
        "origin",
        branch_ref,
    ]
    res = subprocess.run(push_cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to push repository to {remote_url}: {res.stderr.strip()}")


def ensure_github_repo_and_push(
    project_dir: Path,
    owner: str,
    repo_name: str,
    *,
    public: bool = False,
    gh_token: str | None = None,
    api_fn: Any = None,
    push_fn: Any = None,
) -> str:
    """Ensures github.com/<owner>/<repo_name> exists and pushes HEAD without persisting tokens."""
    return ensure_github_repo_and_push_details(
        project_dir, owner, repo_name, public=public, gh_token=gh_token, api_fn=api_fn, push_fn=push_fn
    ).full_name


def ensure_github_repo_and_push_details(
    project_dir: Path,
    owner: str,
    repo_name: str,
    *,
    public: bool = False,
    gh_token: str | None = None,
    api_fn: Any = None,
    push_fn: Any = None,
) -> GitHubPushResult:
    """Pushes the current branch and resolves the remote default-branch revision."""
    token = resolve_gh_token(gh_token)
    if not token:
        raise ValueError("GitHub token (GH_TOKEN) is required for --github.")

    call_api = api_fn or _github_api_request
    do_push = push_fn or _push_git_branch

    status_code, repo_data = call_api("GET", f"/repos/{owner}/{repo_name}", token, None)
    created = False
    if status_code == 404:
        payload = {"name": repo_name, "private": not public, "auto_init": False}
        create_code, created_data = call_api("POST", f"/orgs/{owner}/repos", token, payload)
        if create_code == 404:
            # Owner may be a personal user account rather than an organization
            create_code, created_data = call_api("POST", "/user/repos", token, payload)
        if create_code not in (200, 201):
            detail = created_data.get("message", f"HTTP {create_code}")
            raise RuntimeError(f"Failed to create GitHub repository {owner}/{repo_name}: {detail}")
        repo_data = created_data
        created = True
    elif status_code != 200:
        detail = repo_data.get("message", f"HTTP {status_code}")
        raise RuntimeError(f"Failed checking GitHub repository {owner}/{repo_name}: {detail}")

    full_name = repo_data.get("full_name") or f"{owner}/{repo_name}"
    remote_url = repo_data.get("clone_url") or f"https://github.com/{full_name}.git"
    branch_result = subprocess.run(
        ["git", "-C", str(project_dir), "branch", "--show-current"],
        capture_output=True, text=True, check=False,
    )
    head_result = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--verify", "HEAD"],
        capture_output=True, text=True, check=False,
    )
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
    project_commit = head_result.stdout.strip() if head_result.returncode == 0 else None
    default_branch = repo_data.get("default_branch")
    if not default_branch and created:
        default_branch = branch
    push_target = str(default_branch) if created and isinstance(default_branch, str) and default_branch else None
    if push_fn is None:
        _push_git_branch(project_dir, remote_url, token, target_branch=push_target)
    else:
        do_push(project_dir, remote_url, token)
    pushed_branch = push_target or branch
    default_branch_commit = None
    if default_branch:
        commit_path = (
            f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo_name, safe='')}"
            f"/commits/{urllib.parse.quote(str(default_branch), safe='')}"
        )
        commit_status, commit_data = call_api("GET", commit_path, token, None)
        if commit_status == 200 and isinstance(commit_data.get("sha"), str):
            default_branch_commit = commit_data["sha"]
    return GitHubPushResult(
        full_name=full_name,
        created=created,
        branch=pushed_branch,
        default_branch=default_branch if isinstance(default_branch, str) else None,
        project_commit=project_commit,
        default_branch_commit=default_branch_commit,
    )


def wire_cloud_resources(
    project_name: str,
    project_dir: Path,
    options: CloudWiringOptions,
    *,
    repo_root: Path | None = None,
    create_db_fn: Any = None,
    create_s3_fn: Any = None,
    push_vault_fn: Any = None,
    launch_fn: Any = None,
    github_fn: Any = None,
    deploy_fn: Any = None,
    manifest_store: ProjectManifestStore | None = None,
    receipt_store: InventoryReceiptStore | None = None,
    inventory_pending_fn: Any = None,
) -> CloudWiringResult:
    """Executes requested cloud provisioning steps after local App Template scaffolding."""
    creds = resolve_factory_credentials(repo_root=repo_root or resolve_factory_root(), mutate_environ=True)
    extra_env = creds.extra_env
    gh_token = os.environ.get("GH_TOKEN") or creds.gh_token or resolve_gh_token()
    default_org = os.environ.get("GH_ORG_NAME") or creds.gh_org_name
    rp_domain = (
        os.environ.get("RESOURCE_PLANE_DOMAIN")
        or extra_env.get("RESOURCE_PLANE_DOMAIN")
        or os.environ.get("DB_HOST_DOMAIN")
        or extra_env.get("DB_HOST_DOMAIN")
        or resolve_default_resource_plane_domain(dotenv=extra_env)
    )
    rp_token = (
        os.environ.get("RESOURCE_PLANE_ADMIN_TOKEN")
        or extra_env.get("RESOURCE_PLANE_ADMIN_TOKEN")
        or os.environ.get("DB_HOST_ADMIN_TOKEN")
        or extra_env.get("DB_HOST_ADMIN_TOKEN")
    )

    result = CloudWiringResult()
    owner = options.org_name or default_org
    bare_repo = (options.repo_name or project_name).strip().rstrip("/").rsplit("/", 1)[-1]
    needs_github_owner = options.github or options.push_vault or options.launch
    if needs_github_owner or "/" in (options.repo_name or ""):
        owner, bare_repo = _resolve_repo_owner_and_name(
            project_name, options.repo_name, options.org_name, default_org
        )
    target_repo = f"{owner}/{bare_repo}" if owner else bare_repo
    env_file = project_dir / ".env"

    if options.github:
        if github_fn is None:
            pushed = ensure_github_repo_and_push_details(
                project_dir, owner, bare_repo, public=options.public_repo, gh_token=gh_token,
            )
        else:
            injected = github_fn(
                project_dir, owner, bare_repo, public=options.public_repo, gh_token=gh_token,
            )
            pushed = injected if isinstance(injected, GitHubPushResult) else GitHubPushResult(
                str(injected), False, None, None, None, None,
            )
        result.github_repo = pushed.full_name
        result.github_repo_created = pushed.created
        entry = None
        release = options.app_template_release
        if (
            options.app_template_verified and release and release.get("version")
            and pushed.project_commit and pushed.project_commit == pushed.default_branch_commit
            and pushed.branch and pushed.branch == pushed.default_branch
        ):
            entry = {"version": release["version"], "verified_commit": pushed.project_commit}
        inventory = record_scaffold_project(
            owner=owner,
            config_owner=default_org or owner,
            token=gh_token or "",
            repo=bare_repo,
            created=pushed.created,
            feature_entry=entry,
            project_commit=pushed.project_commit,
            default_branch=pushed.default_branch,
            manifest_store=manifest_store,
            receipt_store=receipt_store,
        )
        result.project_registered = inventory.registered
        result.template_recorded = inventory.recorded_feature == "app-template"
        result.inventory_receipt_id = inventory.receipt_id
        result.inventory_message = inventory.skipped_reason
        if result.inventory_receipt_id and inventory_pending_fn:
            inventory_pending_fn(result.inventory_receipt_id)

    if options.provision_db:
        db_impl = create_db_fn or create_database_connection
        db_name = options.db_name or sanitize_db_name(bare_repo)
        db_info = db_impl(
            database_name=db_name,
            project_name=bare_repo,
            domain=rp_domain,
            token=rp_token,
        )
        update_env_file(env_file, "DATABASE_URL", db_info.connection_string)
        result.database_info = db_info

    if options.provision_s3:
        s3_impl = create_s3_fn or create_s3_bucket
        bucket_name = options.bucket_name or sanitize_bucket_name(bare_repo)
        s3_info = s3_impl(
            bucket_name=bucket_name,
            project_name=bare_repo,
            domain=rp_domain,
            token=rp_token,
        )
        write_s3_env_vars(env_file, s3_info)
        result.s3_info = s3_info

    if options.push_vault:
        push_impl = push_vault_fn or push_repo_env
        push_res = push_impl(
            repo_dir=project_dir,
            env_file=env_file,
            repo_name=bare_repo,
            org_name=owner,
            gh_token=gh_token,
        )
        if not getattr(push_res, "success", False):
            raise RuntimeError(f"Failed pushing secrets to Central Config Store: {getattr(push_res, 'message', push_res)}")
        result.vault_pushed = True

    if options.launch:
        launcher = launch_fn or launch_sandbox
        req = LaunchRequest(
            repo=target_repo,
            t3=options.t3,
            react_native=options.mobile_app,
            vm=options.vm,
            profile=options.profile,
        )
        launched = launcher(req, register_ssh_config=True)
        result.launch_response = launched.to_response() if hasattr(launched, "to_response") else launched[1]

    if options.deploy:
        from sandbox.app_deploy import AppDeployRequest, deploy_app

        deploy_impl = deploy_fn or deploy_app
        deploy_req = AppDeployRequest(
            target=str(project_dir),
            repo=target_repo if (options.repo_name or options.github or options.org_name) else None,
            subdomain=options.subdomain,
            base_domain=options.base_domain,
            skip_migrate=options.skip_migrate,
            profile=options.profile,
        )
        result.deploy_result = deploy_impl(deploy_req, repo_root=repo_root)

    return result
