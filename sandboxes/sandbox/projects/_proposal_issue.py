"""The public issue for a Project Absorption Proposal, composed from the stored proposal and nothing else (ADR 0142).

One source of truth: the proposal's title, area, criterion, evidence and generality in the private report are filled
into a fixed template. The text the guard checks, the operator approves (by its sha256) and GitHub receives is this
one text, so an agent that is refused edits the proposal and saves the report again.

The template's headings match `.github/ISSUE_TEMPLATE/absorption-proposal.md`; a test keeps them in step.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from sandbox.projects._comparison import CRITERIA, Proposal
from sandbox.projects._comparison_areas import AREAS
from sandbox.projects._registry import FeatureRegistry

LABELS = ("enhancement", "absorption-proposal")
TITLE_PREFIX = "[ABSORB]: "
HEADINGS = ("Area", "Practice", "Criterion", "Evidence", "Why it applies to every project")

CRITERION_TEXT = {
    "removes-dependency": "It removes a dependency or code for the same behavior.",
    "safer-default": "It gives a safer default or fixes a failure the factory's version has.",
    "tests": "It is covered by tests the factory lacks.",
    "contracts": "It fits the factory's service contracts (ADR 0139) or improves them without breaking projects.",
}
assert set(CRITERION_TEXT) == set(CRITERIA)


class FilingTargetError(ValueError):
    """The registry names no repository to file the proposal in."""


@dataclass(frozen=True)
class IssueText:
    """The exact text of the public issue, line by line with the proposal field each line came from."""

    repository: str
    title: str
    body: str
    lines: tuple[tuple[str, str], ...]   # (field, line) in the order the text is printed

    @property
    def text(self) -> str:
        """What the operator approves, and what `sha256` covers: the header, the title and the body as printed."""
        return "\n".join(line for _, line in self.lines)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def field_of(self, line_number: int) -> str:
        return self.lines[line_number - 1][0] if 1 <= line_number <= len(self.lines) else "text"


def filing_repository(registry: FeatureRegistry) -> str:
    """The repository named in `distribution.repository` of app-template/features.json."""
    if registry.distribution is None or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", registry.distribution.repository):
        raise FilingTargetError("app-template/features.json names no `distribution.repository` to file the proposal in.")
    return registry.distribution.repository


def _clean(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n"))


def compose_issue(proposal: Proposal, repository: str) -> IssueText:
    """Fill the fixed template with the proposal's stored fields."""
    covers = next(area.covers for area in AREAS if area.area_id == proposal.area)
    title = TITLE_PREFIX + " ".join(proposal.title.split())
    sections = (
        ("area", f"`{proposal.area}`: {covers}"),
        ("title", " ".join(proposal.title.split())),
        ("criterion", f"`{proposal.criterion}`: {CRITERION_TEXT[proposal.criterion]}"),
        ("evidence", _clean(proposal.evidence)),
        ("generality", _clean(proposal.generality)),
    )
    lines: list[tuple[str, str]] = [
        ("header", f"Repository: {repository}"), ("header", f"Labels: {', '.join(LABELS)}"),
        ("title", f"Title: {title}"), ("header", ""),
    ]
    for heading, (field_name, content) in zip(HEADINGS, sections, strict=True):
        lines.append(("template", f"## {heading}"))
        lines.extend((field_name, line) for line in content.split("\n"))
        lines.append(("template", ""))
    lines.append(("template", f"Proposal id: `{proposal.id}`. Filed by the factory's own tool after the operator "
                              "approved this exact text (ADR 0142)."))
    body_start = next(i for i, (_, line) in enumerate(lines) if line == f"## {HEADINGS[0]}")
    return IssueText(repository, title, "\n".join(line for _, line in lines[body_start:]), tuple(lines))
