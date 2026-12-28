"""Modal Sandbox Management Tool.

Allows querying, inspecting, and terminating ephemeral Modal sandboxes by their
Modal Sandbox ID (sb-...) or their remote-control instance name (e.g. software-factory-286b1142)
across multiple Modal workspace profiles.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from typing import Any

# Ensure repository root is on sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# The Modal SDK reads its configuration when `modal` is imported, so a malformed file fails this import, before any
# argument is parsed. The failure is held rather than raised: --check reports it as an inconclusive probe, and the other
# subcommands re-raise it. The SDK's install-failure banner goes to stdout during that import, so stdout is held too.
_import_stdout = io.StringIO()
_lifecycle_import_error: Exception | None = None
try:
    with redirect_stdout(_import_stdout):
        from sandbox.lifecycle import (
            get_sandboxes,
            probe_sandbox_by_id,
            profile_scope,
            resolve_instance_name,
            terminate_sandbox,
            terminate_sandboxes,
        )
except Exception as exc:
    _lifecycle_import_error = exc
else:
    sys.stdout.write(_import_stdout.getvalue())

__all__ = [
    "get_sandboxes",
    "probe_sandbox_by_id",
    "resolve_instance_name",
    "terminate_sandbox",
    "terminate_sandboxes",
    "main",
]


def _scope_note(
    app: str,
    all_apps: bool,
    widened: bool,
    lookup_failures: list[dict[str, str]],
) -> tuple[str, list[str]]:
    """Describes which Apps a listing covers, and any listing step that failed and hid sandboxes."""
    if all_apps:
        scope = "Scope: all Apps in this environment (--all-apps); stopped sandboxes and stopped Apps are not listed."
    elif widened:
        scope = (
            f"Scope: all Apps in this environment, widened because the --terminate/--keep targets are not under "
            f"App '{app}'; stopped sandboxes and stopped Apps are not listed."
        )
    else:
        scope = (
            f"Scope: App '{app}' only; sandboxes under other Apps are excluded. "
            "Pass --all-apps to list every App in this environment."
        )
    warnings = [
        f"Warning: {f['step']} failed for profile '{f['profile']}' ({f['error']}); "
        "its sandboxes are missing from this listing."
        for f in lookup_failures
    ]
    return scope, warnings


def _profiles_note(profile: str | None, queried: str, unqueried: list[str] | None) -> list[str]:
    """The Profiles note for a default selection, shared by the listing and by terminate, keep and refusal output."""
    if profile is not None:
        return []
    if unqueried is None:
        return [
            f"Profiles: active profile '{queried}'; the configured profile list could not be read, so other profiles "
            "may not be queried. Pass --profile all to list every profile."
        ]
    if not unqueried:
        return []
    return [
        f"Profiles: active profile '{queried}' only; not queried: {', '.join(unqueried)}. "
        "Pass --profile all to list every profile."
    ]


def _refuse_unresolved(
    unresolved: list[str], scope_lines: list[str], profile_json: dict[str, Any], as_json: bool
) -> int:
    """Refuses a --terminate or --keep request that names a sandbox the listing does not return. Terminates nothing."""
    message = (
        f"Not terminated: no listed sandbox matches {', '.join(unresolved)}. Nothing was terminated. "
        "Use --check <sandbox-id> for a read-only per-ID check across profiles, or widen the listing with "
        "--profile all or --all-apps."
    )
    if as_json:
        print(json.dumps(
            {"action": "unresolved", "unresolved": unresolved, "message": message, "profile_scope": profile_json},
            indent=2,
        ))
    else:
        print(message, file=sys.stderr)
        print("\n".join(scope_lines), file=sys.stderr)
    return 1


def _modal_config_path() -> Path:
    """The Modal configuration file that sandbox/profiles.py reads: MODAL_CONFIG_PATH, else ~/.modal.toml. Derived here
    because importing that module imports modal."""
    return Path(os.environ.get("MODAL_CONFIG_PATH") or Path.home() / ".modal.toml").expanduser().resolve()


def _lifecycle_import_failure(sandbox_id: str, exc: Exception) -> dict[str, Any]:
    """The probe-shaped result for --check when importing the Modal lifecycle module failed. It is inconclusive, never
    absence. Only the error's type is named, because the SDK's message embeds the configuration parser's text."""
    error = (
        f"profiles could not be loaded: modal config {_modal_config_path()} could not be read or parsed "
        f"({type(exc).__name__})"
    )
    return {
        "id": sandbox_id,
        "status": "inconclusive",
        "owner_profile": None,
        "creator": None,
        "profiles": [{"profile": None, "outcome": "inconclusive", "error": error}],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List, inspect, and terminate Modal sandboxes by ID or instance name across profiles."
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="Modal workspace profile (default: the active profile; 'all' lists every configured profile)",
    )
    parser.add_argument("--app", default="software-factory", help="Modal App name (default: software-factory)")
    parser.add_argument("--all-apps", action="store_true", help="Scan environment-wide without scoping to an App")
    parser.add_argument(
        "--list",
        action="store_true",
        help="List the active profile's sandboxes under the App scope (--app, default software-factory); "
        "--all-apps lists every App and --profile all lists every profile",
    )
    parser.add_argument("--terminate", nargs="+", help="Sandbox IDs or instance names to terminate")
    parser.add_argument(
        "--keep",
        nargs="+",
        help="Sandbox IDs or instance names to preserve (all other running sandboxes are terminated)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the action without actually terminating any sandboxes",
    )
    parser.add_argument("--json", action="store_true", help="Output results in JSON format")
    parser.add_argument(
        "--check",
        metavar="SANDBOX_ID",
        help="Read-only per-ID check of one sandbox across configured profiles; prints JSON "
        "(exit 0 when found or absent, 2 when inconclusive)",
    )

    args = parser.parse_args()

    # Conflicting actions are refused before anything is listed or terminated, rather than one silently winning.
    if args.list and (args.terminate or args.keep):
        parser.error("--list cannot be combined with --terminate or --keep; nothing was terminated")
    if args.terminate and args.keep:
        parser.error("--terminate cannot be combined with --keep; nothing was terminated")

    if args.check:
        if args.terminate or args.keep:
            parser.error("--check is read-only and cannot be combined with --terminate or --keep")
        if _lifecycle_import_error is not None:
            print(json.dumps(_lifecycle_import_failure(args.check, _lifecycle_import_error), indent=2))
            return 2
        result = probe_sandbox_by_id(args.check)
        print(json.dumps(result, indent=2))
        return 2 if result["status"] == "inconclusive" else 0

    if _lifecycle_import_error is not None:
        # Every other subcommand needs the Modal SDK: replay the held stdout, then re-raise the same error.
        sys.stdout.write(_import_stdout.getvalue())
        raise _lifecycle_import_error

    lookup_failures: list[dict[str, str]] = []
    sandboxes = get_sandboxes(
        app_name=args.app, all_apps=args.all_apps, profile=args.profile, lookup_failures=lookup_failures
    )
    running_sandboxes = [s for s in sandboxes if s["running"]]

    targets = (args.terminate or []) + (args.keep or [])
    widened = False
    if targets and not args.all_apps and args.app == "software-factory":
        known = {s["id"] for s in running_sandboxes} | {s["name"] for s in running_sandboxes if s["name"]}
        if not any(t in known for t in targets):
            widened_failures: list[dict[str, str]] = []
            all_sandboxes = get_sandboxes(all_apps=True, profile=args.profile, lookup_failures=widened_failures)
            all_running = [s for s in all_sandboxes if s["running"]]
            known_all = {s["id"] for s in all_running} | {s["name"] for s in all_running if s["name"]}
            if any(t in known_all for t in targets):
                sandboxes = all_sandboxes
                running_sandboxes = all_running
                widened = True
                lookup_failures = widened_failures

    scope, warnings = _scope_note(args.app, args.all_apps, widened, lookup_failures)
    if args.json:
        # --json stdout stays a bare list; only a failed App lookup is reported, on stderr.
        for line in warnings:
            print(line, file=sys.stderr)

    if args.list or (not args.terminate and not args.keep):
        if args.json:
            print(json.dumps(sandboxes, indent=2))
        else:
            queried, unqueried = profile_scope(args.profile)
            profile_label = f" [Profile: {args.profile}]" if args.profile else f" [Active Profile: {queried}]"
            print(f"Active Sandboxes{profile_label} ({len(running_sandboxes)} running / {len(sandboxes)} total):")
            print("\n".join((*_profiles_note(args.profile, queried, unqueried), scope, *warnings)))
            for sb in sandboxes:
                status = "RUNNING" if sb["running"] else f"STOPPED (exit {sb['exit_code']})"
                name_str = f" [{sb['name']}]" if sb.get("name") else ""
                prof_str = f" ({sb['profile']})" if sb.get("profile") else ""
                print(f"  {sb['id']}{name_str}{prof_str}: {status}")
        return 0

    # Terminate and keep name the profile scope the listing reports: in the text, and as one additive JSON key.
    queried, unqueried = profile_scope(args.profile)
    scope_lines = [*_profiles_note(args.profile, queried, unqueried), scope, *warnings]
    profile_json = {"queried": queried, "not_queried": unqueried}

    listed = {s["id"] for s in sandboxes} | {s["name"] for s in sandboxes if s["name"]}
    unresolved = [t for t in dict.fromkeys([*(args.terminate or []), *(args.keep or [])]) if t not in listed]
    if unresolved:
        return _refuse_unresolved(unresolved, scope_lines, profile_json, args.json)

    to_terminate: list[dict[str, Any]] = []
    to_keep: list[dict[str, Any]] = []

    if args.keep:
        keep_set = set(args.keep)
        for sb in running_sandboxes:
            if sb["id"] in keep_set or (sb["name"] and sb["name"] in keep_set):
                to_keep.append(sb)
            else:
                to_terminate.append(sb)
    elif args.terminate:
        term_set = set(args.terminate)
        for sb in running_sandboxes:
            if sb["id"] in term_set or (sb["name"] and sb["name"] in term_set):
                to_terminate.append(sb)
            else:
                to_keep.append(sb)

    if not to_terminate:
        if args.json:
            print(json.dumps({
                "action": "none",
                "message": "No matching sandboxes to terminate.",
                "running": running_sandboxes,
                "profile_scope": profile_json,
            }, indent=2))
        else:
            print("No matching sandboxes to terminate.")
            print("\n".join(scope_lines))
            print("Running sandboxes:")
            for sb in running_sandboxes:
                prof_str = f" ({sb['profile']})" if sb.get("profile") else ""
                print(f"  {sb['id']} ({sb['name']}){prof_str}")
        return 0

    target_ids = [sb["id"] for sb in to_terminate]
    results = terminate_sandboxes(target_ids, dry_run=args.dry_run, profile=args.profile)

    if args.json:
        print(json.dumps({
            "action": "terminate",
            "dry_run": args.dry_run,
            "terminated": results,
            "kept": to_keep,
            "profile_scope": profile_json,
        }, indent=2))
    else:
        prefix = "[DRY-RUN] Would terminate" if args.dry_run else "Terminated"
        print(f"{prefix} {len(results)} sandbox(es):")
        for res in results:
            matching_sb = next((s for s in to_terminate if s["id"] == res["id"]), None)
            name_label = f" ({matching_sb['name']})" if matching_sb and matching_sb["name"] else ""
            status_label = f" -> {res['status']}" if not args.dry_run else ""
            print(f"  {res['id']}{name_label}{status_label}")

        print(f"\nKept {len(to_keep)} active sandbox(es):")
        for sb in to_keep:
            name_label = f" ({sb['name']})" if sb["name"] else ""
            print(f"  {sb['id']}{name_label}")
        print("\n".join(scope_lines))

    # A failed termination is reported by name and fails the command; the result list above keeps every status.
    failed = [res for res in results if res["status"] == "error"]
    for res in failed:
        print(f"Termination failed for {res['id']}: {res.get('error', 'unknown error')}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
