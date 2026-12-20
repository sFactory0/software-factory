"""`projects preview` and `projects import`: the guided skill's Project API steps."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sandbox.config_store import CentralConfigStore, ConfigStoreError
from sandbox.projects._manifest import ProjectManifestStore, validate_repo_name
from sandbox.projects._remote_store import (
    RemoteProjectRecordStore,
    open_project_record_store,
)
from sandbox.projects._route_helpers import (
    ProjectAdoptionPayload,
    build_adoption_preview,
)


def add_adopt_parsers(commands: Any) -> None:
    preview = commands.add_parser(
        "preview",
        help="Show the exact adoption text and sha256 without writing anything.",
    )
    preview.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    preview.add_argument("--feature", action="append", default=[], dest="features")
    preview.add_argument(
        "--signup-email", action="append", default=[], dest="signup_emails"
    )
    preview.add_argument(
        "--signup-open",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Open sign-up (default) or close it to the allowlist.",
    )
    preview.add_argument(
        "--json", action="store_true", help="Print the preview as JSON."
    )
    preview.add_argument(
        "--org", default=None, help="GitHub organization hosting the repository."
    )
    preview.add_argument(
        "--token", default=None, help="GitHub token (defaults to GH_TOKEN)."
    )

    import_records = commands.add_parser(
        "import",
        help="Import project records and environments from the Central Config Store into the Factory Host Project Store.",
    )
    import_records.add_argument(
        "--org", default=None, help="GitHub organization hosting the config store."
    )
    import_records.add_argument(
        "--token", default=None, help="GitHub token (defaults to GH_TOKEN)."
    )


def _payload(args: argparse.Namespace) -> ProjectAdoptionPayload:
    return ProjectAdoptionPayload(
        features=list(args.features),
        signup_emails=list(args.signup_emails),
        signup_open=args.signup_open,
    )


def _local_preview(repo: str, payload: ProjectAdoptionPayload, owner: str):
    manifests = ProjectManifestStore(open_project_record_store())
    stored, manifest = manifests.read(repo)
    if stored is None or manifest is None:
        raise ValueError(f"Project '{repo}' is not connected.")
    return build_adoption_preview(
        owner=owner, repo=repo, manifest_features=manifest.features, payload=payload
    )


def run_preview(args: argparse.Namespace, owner: str, token: str) -> int:
    del token
    repo = validate_repo_name(args.repo)
    records = open_project_record_store()
    if isinstance(records, RemoteProjectRecordStore):
        result = records.api(
            "POST",
            f"/api/projects/{repo}/adoption/preview",
            _payload(args).model_dump(),
        )
    else:
        plan, exact_text, sha, resources = _local_preview(repo, _payload(args), owner)
        result = {
            "repo": repo,
            "requested_features": list(plan.requested_features),
            "dependencies": list(plan.dependencies),
            "all_features": list(plan.all_features),
            "provisionable_features": list(plan.provisionable_features),
            "unverified_features": list(plan.unverified_features),
            "signup_emails": list(plan.signup_emails),
            "signup_open": not (
                args.signup_open is False
                or (args.signup_open is None and bool(args.signup_emails))
            ),
            "resources": resources,
            "exact_text": exact_text,
            "sha256": sha,
        }
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(result.get("exact_text", ""))
        print(f"sha256: {result.get('sha256', '')}")
    return 0


def run_import(owner: str, token: str) -> int:
    records = open_project_record_store()
    try:
        if isinstance(records, RemoteProjectRecordStore):
            result = records.api("POST", "/api/project-records/import")
        else:
            report = records.import_from(CentralConfigStore(owner, token))
            result = {
                "imported": report.imported,
                "skipped": report.skipped,
                "conflicts": list(report.conflicts),
            }
    except (ConfigStoreError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(
        f"Imported {result.get('imported', 0)}, skipped {result.get('skipped', 0)}, "
        f"conflicts {len(result.get('conflicts') or [])}."
    )
    for path in result.get("conflicts") or ():
        print(f"  conflict: {path}", file=sys.stderr)
    return 0 if not result.get("conflicts") else 1
