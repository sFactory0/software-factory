"""Command line for ``modal-sandbox projects compare``: the checklist, and the private Comparison Report's store."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

from sandbox.projects._comparison import (
    ComparisonError,
    ComparisonInvalidError,
    parse_report,
    view_data,
)
from sandbox.projects._comparison_areas import areas_as_dicts
from sandbox.projects._comparison_store import ComparisonStore, StoredComparison
from sandbox.projects._compare_file_cli import add_check_and_file_parsers, refuse_in_sandbox, run_proposal_command
from sandbox.projects._filing import FilingDeps
from sandbox.projects._manifest import validate_repo_name
from sandbox.projects._registry import FeatureRegistry, load_registry
from sandbox.projects._remote_store import RemoteProjectRecordStore, open_project_record_store
from sandbox.projects._sandbox_guard import inside_sandbox


def add_compare_parser(commands: Any) -> None:
    parser = commands.add_parser(
        "compare",
        help="Store and read a project's private Comparison Report and the operator's decision on each proposal.",
        description=(
            "A Comparison compares a project's own implementation of what the factory owns with the factory's "
            "(ADR 0142). The agent does the comparing and writes a report; these commands list the checklist, "
            "validate and store the report in the Project Store at projects/<repo>/comparison.yml (never in "
            "the project's repository), read it back, and record the operator's decision on a proposal."
        ),
    )
    sub = parser.add_subparsers(dest="compare_command", metavar="<command>")
    areas = sub.add_parser("areas", help="List the checklist: each area, what it covers, and a package area's package.")
    areas.add_argument("--json", action="store_true", help="Print the checklist as JSON.")
    save = sub.add_parser("save", help="Validate a Comparison Report file and store it, keeping earlier decisions.")
    save.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    save.add_argument("report_file", help="The report, as YAML or JSON.")
    show = sub.add_parser("show", help="Print the stored Comparison and the decisions made on its proposals.")
    show.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    show.add_argument("--json", action="store_true", help="Print the Comparison as JSON.")
    decide = sub.add_parser("decide", help="Record the operator's decision on a proposal. Never runs in a sandbox.")
    decide.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    decide.add_argument("proposal_id", help="The proposal's id, as `show` prints it.")
    decide.add_argument("decision", choices=("declined", "deferred"))
    check, file = add_check_and_file_parsers(sub)
    for command in (save, show, decide, check, file):
        command.add_argument("--org", default=None, help="GitHub organization hosting the config store.")
        command.add_argument("--token", default=None, help="GitHub token (defaults to GH_TOKEN).")
    parser.set_defaults(compare_parser=parser)


def load_report_file(path: str) -> Any:
    """The agent's report file: JSON when it starts like JSON, otherwise YAML."""
    text = Path(path).expanduser().read_text(encoding="utf-8")
    try:
        return json.loads(text) if text.lstrip().startswith("{") else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ComparisonInvalidError([f"{path} is not valid YAML or JSON: {exc}"]) from exc


def render_areas(registry: FeatureRegistry) -> str:
    lines = ["Comparison checklist (one finding per area that has a counterpart in the project):"]
    for row in areas_as_dicts(registry):
        package = f" [{row['package']} {row['version']}]" if row["package"] else ""
        lines.append(f"  {row['area']:<9} {row['covers']}{package}")
    return "\n".join(lines)


def render_show(repository: str, stored: StoredComparison) -> str:
    view = stored.view()
    lines = [f"Comparison of {repository} at commit {view.compared_commit}", "Areas:"]
    lines += [f"  {a.area:<9} {a.verdict:<15} {a.reason}" for a in view.areas] or ["  (none)"]
    lines.append(f"Proposals ({len(view.proposals)}):")
    for p in view.proposals:
        lines.append(f"  {p.id}  [{p.status}]  {p.criterion}  {p.title}" + (f"  {p.issue_url}" if p.issue_url else ""))
    if not view.proposals:
        lines.append("  (none)")
    current = {p.id for p in view.proposals}
    earlier = [(pid, d) for pid, d in sorted(stored.decisions.items()) if pid not in current]
    if earlier:
        lines.append("Earlier decisions:")
        lines += [f"  {pid}  [{d.status}]" + (f"  {d.issue_url}" if d.issue_url else "") for pid, d in earlier]
    return "\n".join(lines)


def show_data(repository: str, stored: StoredComparison) -> dict[str, Any]:
    return {
        "repository": repository, "latest": view_data(stored.view()),
        "decisions": {pid: {k: v for k, v in (("status", d.status), ("issue_url", d.issue_url)) if v is not None}
                      for pid, d in sorted(stored.decisions.items())},
    }


def run_compare(args: argparse.Namespace, credentials: Callable[[], tuple[str, str]], *,
                store: ComparisonStore | None = None, registry: FeatureRegistry | None = None,
                environ: Mapping[str, str] | None = None, filing: FilingDeps | None = None) -> int:
    command = args.compare_command
    if command is None:
        args.compare_parser.print_help(sys.stderr)
        return 2
    if command == "areas":
        registry = registry or load_registry()
        print(json.dumps(areas_as_dicts(registry), indent=2) if args.json else render_areas(registry))
        return 0
    repo = validate_repo_name(args.repo)
    records = None if store is not None else open_project_record_store()
    remote = isinstance(records, RemoteProjectRecordStore)
    if command == "decide" and inside_sandbox(environ) and not remote:
        raise ComparisonError("decide records the operator's decision, so it never runs inside a project's sandbox. "
                              "Run it from your machine or a Factory Host.")
    if command == "file" and not remote:
        refuse_in_sandbox(environ)
    owner, token = credentials()
    store = store or ComparisonStore(records)
    repository = f"{owner}/{repo}"
    if command == "file" and remote:
        result = records.api(
            "POST",
            f"/api/projects/{repo}/comparison/{args.proposal_id}/file",
            {
                "confirm": args.confirm,
                "record_filed": args.record_filed,
            },
        )
        print(f"Filed {result.get('issue_url')} and recorded it in the private Comparison.")
        return 0
    if command in ("check", "file"):
        return run_proposal_command(
            args,
            store=store,
            registry=registry,
            filing=filing,
            environ=environ,
            owner=owner,
            token=token,
            repo=repo,
            config_store=open_project_record_store(),
        )
    if command == "save":
        report = parse_report(load_report_file(args.report_file))
        written = store.save(repo, report)
        print(f"{'Saved' if written else 'Already saved'} the Comparison of {repository}: "
              f"{len(report.areas)} areas, {len(report.proposals)} proposals.")
        for proposal in report.proposals:
            print(f"  {proposal.id}")
        return 0
    if command == "decide":
        if remote:
            result = records.api(
                "POST",
                f"/api/projects/{repo}/comparison/{args.proposal_id}/decision",
                {"decision": args.decision},
            )
            print(
                f"{'Recorded' if result.get('recorded') else 'Already recorded'}: "
                f"{args.proposal_id} is {args.decision} for {repository}."
            )
            return 0
        written = store.record_decision(repo, args.proposal_id, args.decision)
        print(f"{'Recorded' if written else 'Already recorded'}: {args.proposal_id} is {args.decision} for {repository}.")
        return 0
    _, stored = store.read(repo)
    if stored is None:
        print(f"No Comparison is saved for {repository}.", file=sys.stderr)
        return 1
    print(json.dumps(show_data(repository, stored), indent=2) if args.json else render_show(repository, stored))
    return 0
