"""`projects compare check` and `file`: the leak guard, and filing a confirmed Project Absorption Proposal.

`check` composes the public issue from a stored proposal and runs the guard; it files nothing. `file` re-runs every
check, prints the exact text and its sha256, and creates the issue only when `--confirm` equals that sha256 and every
check passed. It then records the filing in the private report. It never runs inside a sandbox (the agent drafts and
checks, the operator files) and never edits or comments on an existing issue.
"""

from __future__ import annotations

import argparse
import hmac
import re
import sys
from collections.abc import Callable, Mapping
from typing import Any

from sandbox.projects._comparison import ComparisonError, DecisionRefusedError, Proposal
from sandbox.projects._comparison_store import ComparisonStore, StoredComparison
from sandbox.projects._filing import FilingDeps, build_deps
from sandbox.projects._leak_guard import GuardResult, check_issue
from sandbox.projects._proposal_issue import LABELS, IssueText, compose_issue, filing_repository
from sandbox.projects._registry import FeatureRegistry, load_registry
from sandbox.projects._sandbox_guard import inside_sandbox

_ISSUE_URL = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/[1-9][0-9]*$")
_RULE = "-" * 72


def add_check_and_file_parsers(sub: Any) -> tuple[Any, Any]:
    check = sub.add_parser(
        "check", help="Check a proposal's public issue text for the project's name, copied text and secret values.")
    check.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    check.add_argument("proposal_id", help="The proposal's id, as `show` prints it.")
    file = sub.add_parser(
        "file",
        help="File a confirmed proposal as a public issue after every check passes. Never runs in a sandbox.",
    )
    file.add_argument("repo", help="Bare GitHub repository name in GH_ORG_NAME.")
    file.add_argument("proposal_id", help="The proposal's id, as `show` prints it.")
    file.add_argument("--confirm", metavar="SHA256", default=None,
                      help="The sha256 that a previous run printed for the exact text. The issue is filed only if it "
                           "equals the sha256 of the text as it is now.")
    file.add_argument("--record-filed", metavar="ISSUE_URL", default=None,
                      help="Only record an issue that was already created (after a run that filed it but could not "
                           "record it). Checks nothing and calls no GitHub API.")
    return check, file


def _find(stored: StoredComparison | None, repo: str, proposal_id: str) -> Proposal:
    if stored is None:
        raise ComparisonError(f"No Comparison is saved for '{repo}'; save one first.")
    for proposal in stored.view().proposals:
        if proposal.id == proposal_id:
            return proposal
    raise ComparisonError(f"'{proposal_id}' is not a proposal in the latest Comparison of '{repo}'. "
                          "Run `projects compare show` for the ids.")


def _render_findings(result: GuardResult, *, stream: Any) -> None:
    for finding in result.refusals:
        print(f"  REFUSED [{finding.rule}] {finding.message}", file=stream)
    for finding in result.warnings:
        print(f"  warning [{finding.rule}] {finding.message}", file=stream)
    for note in result.notes:
        print(f"  {note}", file=stream)


def _guard(proposal: Proposal, repo: str, org: str, repository: str, filing: FilingDeps) -> tuple[IssueText, GuardResult]:
    issue = compose_issue(proposal, repository)
    result = check_issue(issue, repo=repo, org=org, factory_repository=repository, sources=filing.sources)
    return issue, result


def _print_text(issue: IssueText) -> None:
    print(_RULE)
    print(issue.text)
    print(_RULE)
    print(f"sha256: {issue.sha256}")


def _refuse(proposal_id: str, result: GuardResult) -> int:
    print(f"REFUSED: the public text of '{proposal_id}' did not pass the leak check. Nothing was filed and no text "
          "is shown. Edit the proposal in the report, save it again (`projects compare save`) and check again.",
          file=sys.stderr)
    _render_findings(result, stream=sys.stderr)
    return 1


def run_proposal_command(
    args: argparse.Namespace, *, store: ComparisonStore, registry: FeatureRegistry | None, filing: FilingDeps | None,
    environ: Mapping[str, str] | None, owner: str, token: str, repo: str,
    config_store: Any = None,
) -> int:
    registry = registry or load_registry()
    repository = filing_repository(registry)
    command = args.compare_command
    _, stored = store.read(repo)
    proposal = _find(stored, repo, args.proposal_id)
    decision = stored.decisions.get(proposal.id)
    if command == "file":
        if decision and decision.status == "filed":
            raise DecisionRefusedError(f"Proposal '{proposal.id}' is already filed as {decision.issue_url}.")
        if decision and decision.status == "declined":
            raise DecisionRefusedError(f"Proposal '{proposal.id}' was declined by the operator. Reopen it with "
                                       f"`decide {proposal.id} deferred` before filing it.")
        if args.record_filed:
            if args.confirm:
                raise ComparisonError("--record-filed records an issue that already exists; do not combine it with --confirm.")
            return _record_filed(store, repo, proposal.id, args.record_filed, repository)
    filing = filing or build_deps(owner, repo, token, repository, config_store or store.store, environ)
    issue, result = _guard(proposal, repo, owner, repository, filing)
    if not result.passed:
        return _refuse(proposal.id, result)
    print(f"The public text of '{proposal.id}' passed the leak check (it would be filed on {repository}).")
    _render_findings(result, stream=sys.stdout)
    _print_text(issue)
    if command == "check":
        print("`projects compare file` runs every check again and files it only after the operator confirms this sha256.")
        return 0
    if args.confirm is None:
        print("Nothing was filed. After you have read the exact text above, file it with:\n"
              f"  modal-sandbox projects compare file {repo} {proposal.id} --confirm {issue.sha256}")
        return 0
    if not hmac.compare_digest(args.confirm.strip().lower(), issue.sha256):
        print("Nothing was filed: --confirm does not equal the sha256 of this text. The text, the repository, the labels "
              "or the title changed since it was confirmed; read it again and confirm this sha256.", file=sys.stderr)
        return 1
    link = filing.create_issue(repository, issue.title, issue.body, LABELS)
    print(f"Filed {link}")
    try:
        written = store.record_decision(repo, proposal.id, "filed", link)
    except Exception as exc:  # noqa: BLE001 - whatever failed, the issue exists and must not be filed twice
        detail = str(exc) if isinstance(exc, ComparisonError) else type(exc).__name__
        print(f"The issue WAS created: {link}\nRecording it in the private report failed: {detail}\n"
              "Do not file it again. Finish the record with:\n"
              f"  modal-sandbox projects compare file {repo} {proposal.id} --record-filed {link}", file=sys.stderr)
        return 2
    print(f"{'Recorded' if written else 'Already recorded'}: {proposal.id} is filed as {link} for {owner}/{repo}.")
    return 0


def _record_filed(store: ComparisonStore, repo: str, proposal_id: str, link: str, repository: str) -> int:
    match = _ISSUE_URL.fullmatch(link)
    if not match or match.group(1).lower() != repository.lower():
        raise ComparisonError(f"--record-filed takes the URL of an issue on {repository}.")
    written = store.record_decision(repo, proposal_id, "filed", link)
    print(f"{'Recorded' if written else 'Already recorded'}: {proposal_id} is filed as {link}.")
    return 0


def refuse_in_sandbox(environ: Mapping[str, str] | None) -> None:
    if inside_sandbox(environ):
        raise ComparisonError("file creates a public issue after the operator confirms its exact text, so it never runs "
                              "inside a project's sandbox. Run it from your machine or a Factory Host.")
