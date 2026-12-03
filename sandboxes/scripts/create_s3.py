#!/usr/bin/env python3
"""CLI utility to provision and resolve S3 object storage buckets on db-host.

Provisions a SeaweedFS S3 bucket under an auto-detected or specified project
on db-host, retrieves IAM access credentials, and prints details without
writing a file.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

# Ensure repository root is on sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Attempt to load local .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from sandbox.s3_host import S3BucketInfo, create_s3_bucket


def create_parser() -> argparse.ArgumentParser:
    """Builds argument parser for create-s3 CLI."""
    parser = argparse.ArgumentParser(
        prog="create-s3",
        description="Provision a new S3 object storage bucket and credentials on db-host.",
    )
    parser.add_argument(
        "name",
        metavar="BUCKET_NAME",
        help="Name of the S3 bucket to provision or resolve (3-63 lowercase alphanumeric/hyphen chars).",
    )
    parser.add_argument(
        "-p",
        "--project",
        default=None,
        metavar="PROJECT",
        help="Project name on db-host (defaults to current Git repo name or 'default').",
    )
    parser.add_argument(
        "--domain",
        default=None,
        metavar="DOMAIN",
        help="db-host domain or URL (defaults to RESOURCE_PLANE_DOMAIN env var).",
    )
    parser.add_argument(
        "--token",
        default=None,
        metavar="TOKEN",
        help="db-host admin authentication token (defaults to RESOURCE_PLANE_ADMIN_TOKEN env var).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw bucket credentials and code snippets as JSON.",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Output only the canonical S3 URI (s3://<bucket-name>).",
    )
    parser.add_argument(
        "--fail-if-exists",
        action="store_true",
        help="Fail if the bucket already exists instead of returning existing credentials.",
    )
    return parser


def format_text_output(info: S3BucketInfo) -> str:
    """Formats bucket details nicely for terminal display."""
    status_str = "Reused existing S3 bucket" if info.already_existed else "Created new S3 bucket"
    status_icon = "🔄" if info.already_existed else "✨"

    lines = [
        f"{status_icon} {status_str}: {info.bucket_name}",
        f"   • Project:         {info.project_name} (ID: {info.project_id})",
        f"   • S3 URI:          {info.s3_uri}",
        f"   • Endpoint:        {info.endpoint}",
        f"   • Region:          {info.region}",
        f"   • Access Key ID:   {info.access_key_id}",
        "",
        "💻 Quick Test (AWS CLI):",
        f"   aws s3 ls {info.s3_uri} --endpoint-url {info.endpoint}",
    ]

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for create-s3."""
    parser = create_parser()
    args = parser.parse_args(argv)

    try:
        info = create_s3_bucket(
            bucket_name=args.name,
            project_name=args.project,
            domain=args.domain,
            token=args.token,
            if_not_exists=not args.fail_if_exists,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        payload = info.as_dict()
        print(json.dumps(payload, indent=2))
    elif args.quiet:
        print(info.s3_uri)
    else:
        print(format_text_output(info))

    return 0


if __name__ == "__main__":
    sys.exit(main())
