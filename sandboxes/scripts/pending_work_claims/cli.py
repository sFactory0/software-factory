"""Command line for the claim helper. Skills call the helper through this entry point only."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from .claims import claim_ids, claim_named, walk
from .github import GhClient
from .locks import DEFAULT_LOCK_DIR, LOCK_FILES, run_with_merge_lock
from .model import (
    ORDERINGS,
    SELECTIONS,
    THREAD_ID,
    USAGE,
    ClaimError,
    UsageError,
    parse_number_list,
    parse_unique_id_list,
)
from .releases import release_named, release_own


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pending_work_claims", description="Claim and release pending-work items.")
    commands = parser.add_subparsers(dest="command", required=True)
    walk_parser = commands.add_parser("walk", help="claim free work items")
    walk_parser.add_argument("--repo", required=True)
    walk_parser.add_argument("--select", required=True, choices=SELECTIONS)
    walk_parser.add_argument("--count", type=int, help="items to claim; omit to claim every free match")
    walk_parser.add_argument("--order", choices=ORDERINGS, default="newest", help="selection order (default newest)")
    walk_parser.add_argument("--dry-run", action="store_true", help="report what would be claimed; write nothing")
    walk_parser.add_argument(
        "--exclude-ids",
        help="comma-separated unique positive integer IDs to skip (already processed by this run)",
    )
    claim_ids_parser = commands.add_parser("claim-ids", help="claim explicit IDs with fail-all pre-claim checks")
    claim_ids_parser.add_argument("--repo", required=True)
    claim_ids_parser.add_argument("--select", required=True, choices=SELECTIONS)
    claim_ids_parser.add_argument("--ids", required=True, help="comma-separated positive integer IDs, no duplicates")
    claim_ids_parser.add_argument(
        "--max-ids", type=int, help="refuse the request before its lock or any write when more IDs are given than this positive integer"
    )
    for name, help_text in (("claim", "claim named items"), ("release-own", "release this thread's claims")):
        named_parser = commands.add_parser(name, help=help_text)
        named_parser.add_argument("--repo", required=True)
        named_parser.add_argument("--issues", default="", help="comma-separated issue numbers")
        named_parser.add_argument("--prs", default="", help="comma-separated pull request numbers")
    release_parser = commands.add_parser("release-named", help="explicit user release: no arguments (every claim), or issues:/prs: lists")
    release_parser.add_argument("--repo", required=True)
    release_parser.add_argument("request", nargs="*", help="omit to release every claim, or pass issues:<n,...> prs:<n,...>")
    merge_parser = commands.add_parser("with-merge-lock", help="run a command while holding the merge lock")
    merge_parser.add_argument("command_args", nargs=argparse.REMAINDER)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
    gh_factory: Callable[[str], GhClient] = GhClient,
    lock_dir: Path | None = None,
) -> int:
    """Run one command. Exit 0 on success, 1 on a failure or a held lock, 2 on a usage error or refusal."""
    args = build_parser().parse_args(argv)
    env = dict(os.environ if environ is None else environ)
    locks = lock_dir or DEFAULT_LOCK_DIR
    try:
        if args.command == "with-merge-lock":
            command = [part for part in args.command_args if part != "--"]
            if not command:
                raise UsageError("with-merge-lock needs a command after --")
            return run_with_merge_lock(command, lock_dir=locks)
        thread_id = env.get("T3CODE_THREAD_ID", "")
        if not THREAD_ID.fullmatch(thread_id):
            raise UsageError(
                "refused: T3CODE_THREAD_ID is missing or malformed. It must be the calling thread's own id, "
                "not another thread's or a guessed one; a caller with none stops and reports."
            )
        parsed_ids = parse_unique_id_list(args.ids) if args.command == "claim-ids" else ()
        if args.command == "claim-ids" and args.max_ids is not None:
            if args.max_ids < 1:
                raise UsageError("--max-ids must be a positive integer")
            if len(parsed_ids) > args.max_ids:
                raise UsageError(f"--ids accepts at most {args.max_ids} IDs")
        exclude_ids = (
            parse_unique_id_list(args.exclude_ids)
            if args.command == "walk" and args.exclude_ids is not None
            else ()
        )
        gh = gh_factory(args.repo)
        claimed_at = datetime.now(timezone.utc)
        lock_path = locks / LOCK_FILES["claim"]
        if args.command == "walk":
            result = walk(
                gh,
                thread_id=thread_id,
                select=args.select,
                count=args.count,
                order=args.order,
                exclude_ids=exclude_ids,
                claimed_at=claimed_at,
                lock_path=lock_path,
                dry_run=args.dry_run,
            )
            print(json.dumps(result, indent=2))
            return 1 if result["failed"] else 0
        if args.command == "claim-ids":
            result = claim_ids(
                gh,
                thread_id=thread_id,
                select=args.select,
                ids=parsed_ids,
                claimed_at=claimed_at,
                lock_path=lock_path,
                max_ids=args.max_ids,
            )
            print(json.dumps(result, indent=2))
            if result["refused"]:
                return 2
            return 1 if result["failed"] else 0
        if args.command == "release-named":
            if args.request and any(not part.strip() for part in args.request):
                raise UsageError(USAGE)
            lines = release_named(gh, request=" ".join(args.request), lock_path=lock_path)
        else:
            issues = parse_number_list(args.issues)
            prs = parse_number_list(args.prs)
            if args.command == "claim":
                lines = claim_named(
                    gh, thread_id=thread_id, issues=issues, prs=prs, claimed_at=claimed_at, lock_path=lock_path
                )
            else:
                lines = release_own(gh, thread_id=thread_id, issues=issues, prs=prs, lock_path=lock_path)
        for line in lines:
            print(line)
        return 1 if any(line.startswith("failed") for line in lines) else 0
    except UsageError as error:
        print(error, file=sys.stderr)
        return 2
    except ClaimError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
