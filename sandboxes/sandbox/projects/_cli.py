"""CLI operations for explicit Factory Project registration and receipt retry."""

from __future__ import annotations

import argparse
import os
import sys

from sandbox.config import resolve_factory_credentials, resolve_factory_root
from sandbox.config_store import CentralConfigStore, ConfigStoreError
from sandbox.env_store import resolve_gh_token
from sandbox.projects._github import ProjectGitHubError, get_default_branch_revision
from sandbox.projects._manifest import (
    ProjectManifestError,
    ProjectManifestStore,
    validate_repo_name,
)
from sandbox.projects._receipts import InventoryReceipt, InventoryReceiptStore


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox projects",
        description="Connect repositories to Software Factory and retry pending feature inventory writes.",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    connect = commands.add_parser("connect", help="Register one existing repository as a Factory Project.")
    connect.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    connect.add_argument("--org", default=None, help="GitHub organization hosting the repository and config store.")
    connect.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    retry = commands.add_parser("retry", help="Retry only a pending Project Feature Manifest update.")
    retry.add_argument("receipt", help="Receipt ID printed by the operation that could not update config.")
    retry.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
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
    store = ProjectManifestStore(CentralConfigStore(owner, token))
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
                "Run the required checks again before recording this App Template release."
            )
    manifests = ProjectManifestStore(CentralConfigStore(owner, token))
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
    receipts = receipt_store or InventoryReceiptStore()
    try:
        if args.command == "connect":
            return _connect(args.repo, args.org, args.token, receipts)
        return _retry(args.receipt, args.token, receipts)
    except (ProjectGitHubError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
