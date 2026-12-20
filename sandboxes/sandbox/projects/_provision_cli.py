"""Command line for ``modal-sandbox projects provision``. It prints names and statuses, never values."""

from __future__ import annotations

import argparse
import hmac
import sys
from typing import Any

from sandbox.config_store import ConfigStoreError
from sandbox.projects._manifest import ProjectManifestStore, validate_repo_name
from sandbox.projects._remote_store import RemoteProjectRecordStore, open_project_record_store
from sandbox.projects._provision import (
    PROVISIONABLE_FEATURES,
    ProvisionError,
    ProvisionReport,
    provision_project,
)
from sandbox.projects._route_helpers import (
    ProjectAdoptionPayload,
    build_adoption_preview,
)
from sandbox.staging_env import STAGING_ENV_NAME


def add_provision_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "provision",
        help="Create a connected project's Resource Plane resources and record their Staging Credentials.",
        description=(
            f"Create the resources a connected project needs in a Resource Plane Project named after the repository, "
            f"and write their credentials to {STAGING_ENV_NAME} in the Project Store (never to a local .env). "
            "Running it again returns the existing resources and leaves existing values unchanged unless asked."
        ),
    )
    parser.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    parser.add_argument(
        "features",
        nargs="*",
        metavar="feature",
        help=f"Features to provision: {', '.join(PROVISIONABLE_FEATURES)}.",
    )
    parser.add_argument(
        "--confirm",
        required=True,
        metavar="SHA256",
        help="The sha256 printed by `projects preview` for the exact adoption text.",
    )
    parser.add_argument(
        "--signup-email",
        action="append",
        default=[],
        dest="signup_emails",
        metavar="EMAIL",
        help="Email allowed to sign up when sign-up is closed (repeatable); written to SIGNUP_ALLOWLIST.",
    )
    parser.add_argument(
        "--signup-open",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Open sign-up for any email in staging (default for new auth: open; an existing "
        "setting is preserved). Use --no-signup-open with --signup-email to restrict it.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help=f"Replace existing {STAGING_ENV_NAME} values for the keys this run provisions (not BETTER_AUTH_SECRET).",
    )
    parser.add_argument(
        "--rotate-auth-secret",
        action="store_true",
        help="Generate a new BETTER_AUTH_SECRET, replacing the existing one (signs everyone out).",
    )
    parser.add_argument(
        "--org",
        default=None,
        help="GitHub organization hosting the repository and config store.",
    )
    parser.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    parser.set_defaults(provision_parser=parser)


def format_report(report: ProvisionReport) -> list[str]:
    lines = [f"Resource Plane Project: {report.resource_plane_project}"]
    lines += [f"  {r.kind} {r.name}: {'created' if r.created else 'already existed'}" for r in report.resources]
    merge = report.merge
    for label, keys in (("added", merge.added), ("replaced", merge.replaced)):
        if keys:
            lines.append(f"{STAGING_ENV_NAME} {label}: {', '.join(keys)}")
    if merge.kept:
        lines.append(
            f"{STAGING_ENV_NAME} kept existing values for: {', '.join(merge.kept)} (pass --overwrite to replace)"
        )
    lines.append(
        f"Wrote {STAGING_ENV_NAME} to the Project Store."
        if report.wrote_staging_env
        else f"{STAGING_ENV_NAME} already up to date; nothing written."
    )
    return lines


def _confirmed_plan(
    args: argparse.Namespace,
    *,
    owner: str,
    repo: str,
    manifests: ProjectManifestStore,
):
    payload = ProjectAdoptionPayload(
        features=list(args.features),
        signup_emails=list(args.signup_emails),
        signup_open=getattr(args, "signup_open", None),
    )
    stored, manifest = manifests.read(repo)
    if stored is None or manifest is None:
        raise ValueError(f"Project '{repo}' is not connected.")
    plan, _exact_text, sha, _resources = build_adoption_preview(
        owner=owner,
        repo=repo,
        manifest_features=manifest.features,
        payload=payload,
    )
    if not hmac.compare_digest(args.confirm.strip().lower(), sha.lower()):
        raise ProvisionError(
            "--confirm does not equal the sha256 of the exact adoption text; "
            "run `projects preview` again and review it."
        )
    return plan, payload


def _format_api_report(result: dict[str, Any]) -> list[str]:
    lines = [f"Resource Plane Project: {result.get('resource_plane_project') or result.get('repo')}"]
    for resource in result.get("resources") or ():
        state = "created" if resource.get("created") else "already existed"
        lines.append(f"  {resource.get('kind')} {resource.get('name')}: {state}")
    for key in ("added_keys", "replaced_keys"):
        values = result.get(key) or []
        if values:
            lines.append(f"{STAGING_ENV_NAME} {key.removesuffix('_keys')}: {', '.join(values)}")
    kept = result.get("kept_keys") or []
    if kept:
        lines.append(f"{STAGING_ENV_NAME} kept existing values for: {', '.join(kept)} (pass --overwrite to replace)")
    lines.append(
        f"Wrote {STAGING_ENV_NAME} to the Project Store."
        if result.get("wrote_staging_env")
        else f"{STAGING_ENV_NAME} already up to date; nothing written."
    )
    return lines


def _remote_provision(store: RemoteProjectRecordStore, args: argparse.Namespace, *, repo: str) -> int:
    result = store.api(
        "POST",
        f"/api/projects/{repo}/provision",
        {
            "features": list(args.features),
            "signup_emails": list(args.signup_emails),
            "signup_open": getattr(args, "signup_open", None),
            "expected_sha256": args.confirm,
            "overwrite": args.overwrite,
            "rotate_auth_secret": args.rotate_auth_secret,
        },
    )
    print("\n".join(_format_api_report(result)))
    return 0


def run_provision(args: argparse.Namespace, owner: str, token: str, **overrides: Any) -> int:
    record_store = overrides.pop("record_store", None)
    if not args.features:
        parser = getattr(args, "provision_parser", None)
        if parser is not None:
            parser.error("provide at least one feature.")
        raise SystemExit(2)
    try:
        if record_store is None:
            record_store = open_project_record_store()
        repo = validate_repo_name(args.repo)
        if isinstance(record_store, RemoteProjectRecordStore):
            return _remote_provision(record_store, args, repo=repo)
        manifests = ProjectManifestStore(record_store)
        plan, payload = _confirmed_plan(args, owner=owner, repo=repo, manifests=manifests)
        features = [f for f in plan.all_features if f in PROVISIONABLE_FEATURES]
        if not features:
            print(f"No Resource Plane features to provision for {repo}; {STAGING_ENV_NAME} unchanged.")
            return 0
        signup_closed = payload.signup_open is False or (
            payload.signup_open is None and bool(payload.signup_emails)
        )
        report = provision_project(
            repo,
            features,
            owner=owner,
            token=token,
            signup_emails=list(plan.signup_emails),
            signup_open=not signup_closed,
            overwrite=args.overwrite,
            rotate_auth_secret=args.rotate_auth_secret,
            store=record_store,
            manifests=manifests,
            **overrides,
        )
    except (ProvisionError, ConfigStoreError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print("\n".join(format_report(report)))
    return 0
