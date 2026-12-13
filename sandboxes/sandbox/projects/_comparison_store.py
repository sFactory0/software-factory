"""The stored Comparison at `projects/<repo>/comparison.yml` in the Project Store (ADR 0142, ADR 0180).

The file holds two things and nothing else: the `latest` Comparison Report, and every `decisions` entry ever
recorded, keyed by proposal id. A later save replaces `latest` and never touches `decisions`, so a decision
survives every later Comparison. The decisions are the only record of a proposal's status. Writes are
conditional on the version read (ADR 0180): a change made after the read is a conflict, not an overwrite.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreHTTPError,
    StoredCommit,
    StoredFile,
)
from sandbox.projects._comparison import (
    ComparisonBusyError,
    ComparisonConflictError,
    ComparisonError,
    ComparisonReport,
    DecisionRefusedError,
    parse_report,
    report_data,
    valid_issue_url,
)
from sandbox.projects._manifest import ProjectManifestStore, validate_repo_name

COMPARISON_SCHEMA_VERSION = 1
DECIDED = ("declined", "deferred", "filed")
_ID = r"^[a-z][a-z0-9-]{0,79}$"


@dataclass(frozen=True)
class Decision:
    status: str
    issue_url: str | None = None


@dataclass(frozen=True)
class StoredComparison:
    latest: ComparisonReport
    decisions: dict[str, Decision] = field(default_factory=dict)

    def view(self) -> ComparisonReport:
        """The latest report with each proposal's recorded status."""
        return self.latest.with_status(self.decisions)


def parse_stored(content: bytes) -> StoredComparison:
    try:
        raw = yaml.safe_load(content.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ComparisonError(f"Stored Comparison is not valid UTF-8 YAML: {exc}") from exc
    if (not isinstance(raw, dict) or type(raw.get("schema_version")) is not int
            or raw["schema_version"] != COMPARISON_SCHEMA_VERSION
            or set(raw) - {"schema_version", "latest", "decisions"}):
        raise ComparisonError(f"Stored Comparison must use schema_version: {COMPARISON_SCHEMA_VERSION} "
                              "with only latest and decisions.")
    decisions: dict[str, Decision] = {}
    block = raw.get("decisions") or {}
    if not isinstance(block, dict):
        raise ComparisonError("Stored Comparison 'decisions' must be a mapping.")
    for proposal, entry in block.items():
        status = entry.get("status") if isinstance(entry, dict) else None
        url = entry.get("issue_url") if isinstance(entry, dict) else None
        if (not isinstance(proposal, str) or not re.fullmatch(_ID, proposal) or status not in DECIDED
                or set(entry) - {"status", "issue_url"} or (status == "filed") != valid_issue_url(url)
                or (status != "filed" and url is not None)):
            raise ComparisonError(f"Stored Comparison has an invalid decision for {proposal!r}.")
        decisions[proposal] = Decision(status, url)
    return StoredComparison(parse_report(raw.get("latest")), decisions)


def serialize_stored(comparison: StoredComparison) -> bytes:
    decisions = {
        proposal: {k: v for k, v in (("status", d.status), ("issue_url", d.issue_url)) if v is not None}
        for proposal, d in sorted(comparison.decisions.items())
    }
    data: dict[str, Any] = {"schema_version": COMPARISON_SCHEMA_VERSION, "latest": report_data(comparison.latest),
                            "decisions": decisions}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")


def _refuse_remembered(report: ComparisonReport, decisions: dict[str, Decision]) -> None:
    """A declined or filed proposal is not proposed again; a deferred one may be."""
    reasons = []
    for proposal in report.proposals:
        decision = decisions.get(proposal.id)
        if decision and decision.status == "declined":
            reasons.append(f"proposal '{proposal.id}' was declined by the operator and is not asked about again "
                           "(ADR 0142 decision 6). Remove it from the report.")
        elif decision and decision.status == "filed":
            reasons.append(f"proposal '{proposal.id}' is already filed as {decision.issue_url}. Remove it from the report.")
    if reasons:
        raise DecisionRefusedError("Comparison not saved:\n" + "\n".join(f"  - {reason}" for reason in reasons))


def _check_transition(proposal: str, existing: Decision | None, new: Decision) -> None:
    if existing and existing.status == "filed":
        raise DecisionRefusedError(f"Proposal '{proposal}' is already filed as {existing.issue_url}; "
                                   "a filed proposal is public and its record does not change.")
    if existing and existing.status == "declined" and new.status == "filed":
        raise DecisionRefusedError(f"Proposal '{proposal}' was declined. Reopen it with `decide {proposal} deferred` "
                                   "before filing it.")


class ComparisonStore:
    """Reads and conditionally writes the stored Comparison of one Factory Project."""

    def __init__(self, store: CentralConfigStore):
        self.store = store

    @staticmethod
    def path(repo: str) -> str:
        return f"projects/{validate_repo_name(repo)}/comparison.yml"

    def read(self, repo: str) -> tuple[StoredFile | None, StoredComparison | None]:
        stored = self.store.read(self.path(repo))
        return stored, parse_stored(stored.content) if stored else None

    def save(self, repo: str, report: ComparisonReport, *, attempts: int = 5) -> StoredCommit | None:
        """Replace `latest`, keeping every decision. Returns None when the same report is already stored."""
        stored, current = self.read(repo)
        if stored is None and self.store.read(ProjectManifestStore.path(repo)) is None:
            raise ComparisonError(f"Factory Project '{repo}' is not connected; run projects connect first.")
        expected_latest = current.latest if current else None
        for _ in range(attempts):
            decisions = current.decisions if current else {}
            _refuse_remembered(report, decisions)
            if current and current.latest == report:
                return None
            try:
                return self.store.write(
                    self.path(repo), serialize_stored(StoredComparison(report, dict(decisions))),
                    f"Save Comparison for {repo}", expected_sha=stored.sha if stored else None,
                )
            except ConfigStoreHTTPError as exc:
                if exc.status != 409 and not exc.creation_collision:
                    raise
                stored, current = self.read(repo)
                if (current.latest if current else None) != expected_latest:
                    raise ComparisonConflictError(
                        f"The Comparison of '{repo}' was saved by someone else after it was read; "
                        "run `projects compare show` and save again.") from exc
        raise ComparisonBusyError("The stored Comparison kept changing; retry after other updates finish.")

    def record_decision(self, repo: str, proposal: str, status: str, issue_url: str | None = None, *,
                        attempts: int = 5) -> StoredCommit | None:
        """Record the operator's decision (or, for A2, a filing) on one proposal. Returns None when it is already recorded."""
        new = Decision(status, issue_url)
        if status not in DECIDED or (status == "filed") != valid_issue_url(issue_url) or (
                status != "filed" and issue_url is not None):
            raise ComparisonError("A decision is declined, deferred, or filed with a public GitHub issue URL.")
        stored, current = self.read(repo)
        expected = current.decisions.get(proposal) if current else None
        for _ in range(attempts):
            if stored is None or current is None:
                raise ComparisonError(f"No Comparison is saved for '{repo}'; save one first.")
            known = proposal in current.decisions or any(p.id == proposal for p in current.latest.proposals)
            if not known:
                raise ComparisonError(f"'{proposal}' is not a proposal of '{repo}'. Run `projects compare show` for the ids.")
            existing = current.decisions.get(proposal)
            if existing != expected:
                raise ComparisonConflictError(f"Proposal '{proposal}' was decided by someone else after it was read; "
                                              "run `projects compare show` and decide again.")
            if existing == new:
                return None
            _check_transition(proposal, existing, new)
            updated = StoredComparison(current.latest, {**current.decisions, proposal: new})
            try:
                return self.store.write(self.path(repo), serialize_stored(updated),
                                        f"Record decision on {proposal} for {repo}", expected_sha=stored.sha)
            except ConfigStoreHTTPError as exc:
                if exc.status != 409 and not exc.creation_collision:
                    raise
                stored, current = self.read(repo)
        raise ComparisonBusyError("The stored Comparison kept changing; retry after other updates finish.")
