"""CLI operations for explicit Factory Project registration and receipt retry."""

from __future__ import annotations

import argparse
import os
import sys

from sandbox.config import resolve_factory_credentials, resolve_factory_root
from sandbox.config_store import ConfigStoreError
from sandbox.env_store import resolve_gh_token
from sandbox.projects._adopt_cli import add_adopt_parsers, run_approve, run_import, run_preview
from sandbox.projects._checkout import fetch_default_branch_checkout
from sandbox.projects._compare_cli import add_compare_parser, run_compare
from sandbox.projects._commands import run_detect, run_migrate
from sandbox.projects._github import ProjectGitHubError, get_default_branch_revision
from sandbox.projects._instructions import instruction_notice
from sandbox.projects._manifest import (
    ProjectManifestError,
    ProjectManifestStore,
    validate_repo_name,
)
from sandbox.projects._provision_cli import add_provision_parser, run_provision
from sandbox.projects._receipts import InventoryReceipt, InventoryReceiptStore
from sandbox.projects._registry import load_registry
from sandbox.projects._remote_store import open_project_record_store
from sandbox.projects._status_cli import add_status_parser, run_status
from sandbox.projects._sync_cli import add_sync_parser, run_sync
from sandbox.projects._verify_cli import add_verify_parser, run_verify


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox projects",
        description="Connect repositories to Software Factory, detect what they use, and manage the feature inventory.",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    connect = commands.add_parser("connect", help="Register one existing repository as a Factory Project.")
    connect.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    connect.add_argument("--org", default=None, help="GitHub organization hosting the repository and config store.")
    connect.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    retry = commands.add_parser("retry", help="Retry only a pending Project Feature Manifest update.")
    retry.add_argument("receipt", help="Receipt ID printed by the operation that could not update config.")
    retry.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    detect = commands.add_parser("detect", help="Read-only: list the services a repository's code uses and its manifest state.")
    detect.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    detect.add_argument("--json", action="store_true", help="Print the report as JSON.")
    detect.add_argument("--org", default=None, help="GitHub organization hosting the repository and config store.")
    detect.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    migrate = commands.add_parser(
        "migrate-manifests", help="Rewrite legacy app-template manifest entries into feature entries.")
    migrate.add_argument("repos", nargs="*", help="Repositories to migrate (default: every connected project).")
    migrate.add_argument("--dry-run", action="store_true", help="Show what would change without writing.")
    migrate.add_argument("--org", default=None, help="GitHub organization hosting the config store.")
    migrate.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    add_provision_parser(commands)
    add_status_parser(commands)
    add_sync_parser(commands)
    add_verify_parser(commands)
    add_compare_parser(commands)
    add_adopt_parsers(commands)
    return parser


def _credentials(token_arg: str | None, owner_arg: str | None = None) -> tuple[str, str]:
    creds = resolve_factory_credentials(repo_root=resolve_factory_root(), mutate_environ=True)
    token = token_arg or os.environ.get("GH_TOKEN") or creds.gh_token or resolve_gh_token()
    owner = owner_arg or os.environ.get("GH_ORG_NAME") or creds.gh_org_name
    if not token:
        raise ValueError("GitHub token is required. Set GH_TOKEN or pass --token.")
    if not owner:
        raise ValueError("GitHub organization is required. Set GH_ORG_NAME or pass --org.")
    return owner, token


def _connect(repo: str, owner_arg: str | None, token_arg: str | None,
             receipt_store: InventoryReceiptStore) -> int:
    owner, token = _credentials(token_arg, owner_arg)
    repo = validate_repo_name(repo)
    get_default_branch_revision(owner, repo, token)
    store = ProjectManifestStore(open_project_record_store())
    try:
        existing, _ = store.read(repo)
        store.register(repo)
    except (ConfigStoreError, ProjectManifestError, OSError) as exc:
        receipt = InventoryReceipt.create(
            owner=owner, repo=repo, feature_id=None, entry=None, expected_feature=None,
        )
        receipt_store.save(receipt)
        print(f"Repository is accessible, but registration is pending: {exc}", file=sys.stderr)
        print(f"Retry only registration with: modal-sandbox projects retry {receipt.receipt_id}", file=sys.stderr)
        return 2
    print(f"{'Already connected' if existing else 'Connected'} {owner}/{repo} to Software Factory.")
    return 0


def _detect(args: argparse.Namespace) -> int:
    owner, token = _credentials(args.token, args.org)
    repo = validate_repo_name(args.repo)
    return run_detect(
        owner=owner, repo=repo, as_json=args.json, revision=get_default_branch_revision(owner, repo, token),
        manifests=ProjectManifestStore(open_project_record_store()), registry=load_registry(),
        fetch=lambda commit, dest: fetch_default_branch_checkout(owner, repo, commit, token, dest),
    )


def _migrate(args: argparse.Namespace) -> int:
    owner, token = _credentials(args.token, args.org)
    return run_migrate(
        manifests=ProjectManifestStore(open_project_record_store()), registry=load_registry(),
        repos=args.repos, dry_run=args.dry_run,
    )


def _retry(receipt_id: str, token_arg: str | None, receipt_store: InventoryReceiptStore) -> int:
    receipt = receipt_store.load(receipt_id)
    owner, token = _credentials(token_arg, receipt.owner)
    if owner.lower() != receipt.owner.lower():
        raise ValueError(f"Retry receipt belongs to {receipt.owner}, not {owner}.")
    if receipt.project_commit:
        remote = get_default_branch_revision(owner, receipt.repo, token)
        if remote.default_branch != receipt.default_branch or remote.commit_sha != receipt.project_commit:
            raise ValueError(
                f"{receipt.owner}/{receipt.repo}'s default branch changed after verification. "
                "Run the required checks again before recording these features."
            )
    manifests = ProjectManifestStore(open_project_record_store())
    if receipt.entries is not None:
        manifests.apply_receipt_entries(receipt.repo, receipt.entries, receipt.expected_entries or {})
    else:
        manifests.apply_receipt(receipt.repo, receipt.feature_id, receipt.entry, receipt.expected_feature)
    receipt_store.remove(receipt_id)
    print(f"Completed pending inventory update for {owner}/{receipt.repo}.")
    return 0


def main(argv: list[str] | None = None, *, receipt_store: InventoryReceiptStore | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help(sys.stderr)
        return 2
    notice = instruction_notice()
    if notice:
        print(notice, file=sys.stderr)
    receipts = receipt_store or InventoryReceiptStore()
    try:
        if args.command == "connect":
            return _connect(args.repo, args.org, args.token, receipts)
        if args.command == "provision":
            if not args.features and not getattr(args, "decision", None):
                args.provision_parser.error("provide at least one feature or --decision <id>.")
            return run_provision(args, *_credentials(args.token, args.org))
        if args.command == "status":
            return run_status(args)
        if args.command == "sync":
            return run_sync(args)
        if args.command == "verify":
            return run_verify(args, lambda: _credentials(args.token, args.org))
        if args.command == "compare":
            return run_compare(args, lambda: _credentials(args.token, args.org))
        if args.command == "detect":
            return _detect(args)
        if args.command == "migrate-manifests":
            return _migrate(args)
        if args.command == "preview":
            return run_preview(args, *_credentials(args.token, args.org))
        if args.command == "approve":
            return run_approve(args, *_credentials(args.token, args.org))
        if args.command == "import":
            return run_import(*_credentials(args.token, args.org))
        return _retry(args.receipt, args.token, receipts)
    except (ProjectGitHubError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
