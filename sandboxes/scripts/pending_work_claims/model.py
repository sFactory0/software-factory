"""Vocabulary for pending-work claims: labels, errors, work items, and the claim comment format."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import re

CLAIM_LABEL = "claimed"
READY_LABEL = "ready-for-agent"
VERIFICATION_LABEL = "only-live-verification"  # marks a Live Verification Issue
OPERATOR_LABEL = "needs-operator-action"  # an item or check waiting on an operator action
SELECTIONS = (READY_LABEL, "open", VERIFICATION_LABEL, OPERATOR_LABEL)
CLAIM_ALL_SELECTIONS = (VERIFICATION_LABEL, OPERATOR_LABEL)  # claim every free match; they take no count
ORDERINGS = ("newest", "oldest")
THREAD_ID = re.compile(r"[A-Za-z0-9-]{1,100}")
CLAIM_MARKER = re.compile(r"<!-- pending-work:claim thread=([A-Za-z0-9-]{1,100}) claimed_at=(\S+) -->")
LINKED_ISSUE = re.compile(r"(?<![\w/&])#(\d+)(?!\d)")
ITEM_LIST = re.compile(r"[1-9]\d*(?:,[1-9]\d*)*")
USAGE = "Usage: $release-claims all | issues:<n[,n...]> prs:<n[,n...]>   (example: issues:12,37 prs:40)"


class ClaimError(Exception):
    """A failure. The message says what state was left behind."""


class UsageError(ClaimError):
    """A malformed request or a refusal. Nothing was changed."""


class LockBusy(ClaimError):
    """The lock stayed busy for the whole wait. Nothing was changed."""


class GhError(ClaimError):
    """A GitHub call failed."""


@dataclass(frozen=True)
class Item:
    """A pull request or issue. GitHub numbers both in one sequence."""

    number: int
    kind: str  # "issue" or "pr"
    title: str
    body: str
    labels: frozenset[str]
    created_at: datetime
    url: str
    state: str  # "open" or "closed"
    base: str = ""
    is_draft: bool = False

    def has_claim(self) -> bool:
        return CLAIM_LABEL in self.labels


def parse_number_list(text: str) -> tuple[int, ...]:
    """Parse `12,37` into numbers; an empty string is no IDs."""
    if not text:
        return ()
    if not ITEM_LIST.fullmatch(text):
        raise UsageError(USAGE)
    return tuple(int(part) for part in text.split(","))


def claim_owner(body: str) -> str | None:
    """The owning thread named by a claim comment, or None for any other comment."""
    match = CLAIM_MARKER.search(body)
    return match.group(1) if match else None


def claim_comment(thread_id: str, claimed_at: datetime) -> str:
    stamp = claimed_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f"<!-- pending-work:claim thread={thread_id} claimed_at={stamp} -->\n"
        f"Claimed by T3 thread `{thread_id}` at {stamp}. The claim is removed when that thread "
        "finishes its run, or when the operator asks for it."
    )


def group_members(item: Item, lookup: Callable[[int], Item | None]) -> list[Item]:
    """A PR travels with the open issues its title or body names as a whole #n (ADR 0237 linked pair).

    A Live Verification Issue never travels with a PR (ADR 0242).
    """
    members = [item]
    if item.kind != "pr":
        return members
    for number in sorted({int(n) for n in LINKED_ISSUE.findall(f"{item.title}\n{item.body}")}):
        linked = lookup(number) if number != item.number else None
        if linked is None or linked.kind != "issue" or linked.state != "open":
            continue
        if VERIFICATION_LABEL not in linked.labels:
            members.append(linked)
    return members
