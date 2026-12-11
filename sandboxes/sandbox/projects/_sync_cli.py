"""Command line for ``modal-sandbox projects sync``: copies factory payload files into a local project checkout."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from sandbox.projects._manifest import validate_repo_name
from sandbox.projects._registry import FeatureRegistry, load_registry
from sandbox.projects._sync import ProjectOwnedFilesError, SyncError, SyncReport, sync_project


def add_sync_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "sync",
        help="Copy the payload files of a project's installed factory packages into its checkout.",
        description=(
            "Copy the payload files (Dockerfile, compose files, workspace files, Drizzle config) of the factory "
            "packages a project has installed into its checkout, and print what changed. The files come from the "
            "installed packages in node_modules, so install dependencies first. It is explicit and idempotent: "
            "nothing runs it on install. An existing file that differs and is not the factory's (it has no "
            '"Factory-owned" header) is the project\'s own: sync stops before writing anything and names it; '
            "move the project's content into its own file and run sync again, or pass --overwrite <path>. "
            "It reads no credentials and makes no network call."
        ),
    )
    parser.add_argument("repo", help="Bare repository name of the project.")
    parser.add_argument("--dir", default=None, metavar="PATH",
                        help="The project checkout (default: ./<repo> if it exists, otherwise the current directory).")
    parser.add_argument("--check", action="store_true",
                        help="Change nothing; list payload files that differ or are missing and exit 1 if any do. "
                             "A project's own file is listed as not-factory.")
    parser.add_argument("--overwrite", action="append", default=[], metavar="PATH",
                        help="Replace this project's own file (a payload path such as docker-compose.yml) with the "
                             "factory's version. Repeat it for each file; the refusal prints the exact flags.")


def resolve_checkout(repo: str, directory: str | None, cwd: Path | None = None) -> Path:
    base = cwd or Path.cwd()
    if directory is not None:
        checkout = Path(directory).expanduser()
        checkout = checkout if checkout.is_absolute() else base / checkout
    else:
        checkout = base / repo if (base / repo).is_dir() else base
    if not checkout.is_dir():
        raise ValueError(f"Project checkout {checkout} is not a directory.")
    return checkout.resolve()


def render_report(report: SyncReport, *, repo: str, check: bool) -> list[str]:
    if not report.packages:
        return [f"{repo} has no factory packages installed; nothing to sync."]
    lines = ["Factory packages: " + ", ".join(
        f"{p.feature_id} {p.version}" + (f" (registry {p.registry_version})" if p.version != p.registry_version else "")
        for p in report.packages)]
    lines += [f"Note: {note}" for note in report.skipped]
    lines += [f"Note: payload file not in the installed version's list, not copied: {name}" for name in report.ignored]
    for change in report.differing:
        lines.append(f"  {change.status:<11} {change.path} ({change.feature_id})")
    total, differing = len(report.changes), len(report.differing)
    if check:
        lines.append(f"{differing} of {total} payload files differ from their package version; run "
                     f"`modal-sandbox projects sync {repo}` to update them." if differing
                     else f"All {total} payload files match their package versions.")
        if report.not_factory:
            lines.append(f"{len(report.not_factory)} of them are not the factory's (no Factory-owned header), so "
                         f"`modal-sandbox projects sync {repo}` stops at them: " + _HOW_TO_PROCEED)
    else:
        lines.append(f"Synced {differing} of {total} payload files." if differing
                     else f"All {total} payload files already match their package versions; nothing changed.")
    return lines


_HOW_TO_PROCEED = ("move the project's own content into its own file, then run sync again, "
                   "or pass --overwrite <path> to replace the file with the factory's version.")


def render_refusal(error: ProjectOwnedFilesError, *, repo: str) -> list[str]:
    flags = " ".join(f"--overwrite {path}" for path in error.paths)
    return [
        "Error: sync stopped before writing anything. These existing files differ from the factory's version and do "
        'not start with the "Factory-owned" header, so they are the project\'s own:',
        *(f"  {path}" for path in error.paths),
        "Move the project's own content into its own file, then run sync again:",
        f"  modal-sandbox projects sync {repo}",
        "To replace them with the factory's version anyway (the project's content in them is lost unless it is committed):",
        f"  modal-sandbox projects sync {repo} {flags}",
    ]


def run_sync(args: argparse.Namespace, *, registry: FeatureRegistry | None = None, cwd: Path | None = None) -> int:
    repo = validate_repo_name(args.repo)
    if args.check and args.overwrite:
        print("Error: --overwrite does nothing with --check, which changes no file.", file=sys.stderr)
        return 1
    try:
        report = sync_project(resolve_checkout(repo, args.dir, cwd), registry or load_registry(), check=args.check,
                              overwrite=args.overwrite)
    except ProjectOwnedFilesError as exc:
        print("\n".join(render_refusal(exc, repo=repo)), file=sys.stderr)
        return 1
    except SyncError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print("\n".join(render_report(report, repo=repo, check=args.check)))
    return 1 if args.check and report.differing else 0
