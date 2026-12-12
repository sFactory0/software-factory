"""Command line for ``modal-sandbox projects status``: one read-only project report."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from sandbox.config import parse_env_file, resolve_factory_credentials, resolve_factory_root
from sandbox.env_store import resolve_gh_token
from sandbox.projects._github import get_default_branch_revision
from sandbox.projects._instructions import read_instruction_status
from sandbox.projects._manifest import ProjectManifestStore, validate_repo_name
from sandbox.projects._registry import load_registry
from sandbox.projects._remote_store import open_project_record_store
from sandbox.projects._status import (
    StatusSection,
    build_status,
    checkout_section,
    deployment_section,
    installed_section,
    instruction_section,
    optional_payload,
    payload_section,
    recorded_section,
    remote_section,
    render_status,
    status_as_dict,
    vercel_deployment_section,
)


def add_status_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "status",
        help="Read-only: report instructions, recorded features, remote head, local checkout, payload, and deployment.",
        description=(
            "Print one read-only report for a Factory Project. Every observation names its source and prints "
            "`unknown` when it cannot be read. The Project Store supplies recorded features; GitHub supplies the "
            "default-branch head; the local checkout supplies branch, head, installed packages and the payload check; "
            "the Hosted App's /api/health supplies deployment state. It writes nothing and prints no secret value. "
            "With no repository it reports the installed instruction contract only."
        ),
    )
    parser.add_argument("repo", nargs="?", default=None, help="Bare GitHub repository name in GH_ORG_NAME.")
    parser.add_argument("--dir", default=None, metavar="PATH",
                        help="The project checkout (default: ./<repo> if it exists, otherwise the current directory).")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON.")
    parser.add_argument("--offline", action="store_true",
                        help="Skip the GitHub and Hosted App reads; report both as unknown.")
    parser.add_argument("--org", default=None, help="GitHub organization hosting the repository.")
    parser.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")


class _UnavailableStore:
    """A Project Store that reports why it could not be opened instead of failing the report."""

    def __init__(self, error: Exception):
        self.error = error

    def read(self, repo: str):
        raise self.error


def _credentials(org: str | None, token_arg: str | None) -> tuple[str, str]:
    try:
        creds = resolve_factory_credentials(repo_root=resolve_factory_root(), mutate_environ=True)
        token = token_arg or os.environ.get("GH_TOKEN") or creds.gh_token or resolve_gh_token()
        owner = org or os.environ.get("GH_ORG_NAME") or creds.gh_org_name
        return owner, token
    except Exception:  # noqa: BLE001 - status reports unknown GitHub access, it does not fail
        return org or os.environ.get("GH_ORG_NAME") or "", token_arg or os.environ.get("GH_TOKEN") or ""


def _checkout(repo: str | None, directory: str | None) -> Path | None:
    if repo is None:
        return None
    base = Path.cwd()
    if directory is not None:
        path = Path(directory).expanduser()
        return path if path.is_absolute() else (base / path)
    candidate = base / repo
    return candidate if candidate.is_dir() else base


def _skipped(key: str, title: str, source: str) -> StatusSection:
    return StatusSection(key, title, source, "unknown", error="Skipped by --offline.")


def run_status(args: argparse.Namespace) -> int:
    repo = validate_repo_name(args.repo) if args.repo else None
    instruction = instruction_section(read_instruction_status())
    if repo is None:
        status = build_status(None, [instruction])
        print(json.dumps(status_as_dict(status), indent=2) if args.json else render_status(status))
        return 0

    try:
        records = open_project_record_store()
    except Exception as exc:  # noqa: BLE001 - the report names the unavailable source
        records = _UnavailableStore(exc)
    manifests = ProjectManifestStore(records)
    try:
        registry = load_registry()
    except (FileNotFoundError, ValueError):
        registry = None
    owner, token = _credentials(args.org, args.token)
    checkout_path = _checkout(repo, args.dir)
    checkout = checkout_section(checkout_path)
    recorded = recorded_section(manifests, repo)
    feature_ids = recorded.facts.get("features") or ()
    vercel_deployment = vercel_deployment_section(records, repo, features=feature_ids)
    if args.offline:
        remote = _skipped("remote", "Default branch", "GitHub")
        deployment = vercel_deployment or _skipped("deployment", "Deployed app", "Hosted App /api/health")
    elif vercel_deployment is not None:
        remote = remote_section(
            (lambda: get_default_branch_revision(owner, repo, token)) if owner and token else None,
            token=token,
        )
        deployment = vercel_deployment
    else:
        remote = remote_section(
            (lambda: get_default_branch_revision(owner, repo, token)) if owner and token else None,
            token=token,
        )
        dotenv: dict[str, str] = {}
        env_file = resolve_factory_root() / ".env"
        if env_file.is_file():
            try:
                dotenv = parse_env_file(env_file)
            except OSError:
                dotenv = {}
        base_domain = os.environ.get("APPS_BASE_DOMAIN") or dotenv.get("APPS_BASE_DOMAIN")
        deployment = deployment_section(repo, feature_ids, base_domain=base_domain)
    sections = [
        instruction,
        recorded,
        remote,
        checkout,
        installed_section(registry, checkout_path if checkout.state == "known" else None),
        payload_section(registry, checkout_path if checkout.state == "known" else None,
                        optional=optional_payload(records, repo)),
        deployment,
    ]
    status = build_status(repo, sections)
    print(json.dumps(status_as_dict(status), indent=2) if args.json else render_status(status))
    return 0


__all__ = ["add_status_parser", "run_status"]
