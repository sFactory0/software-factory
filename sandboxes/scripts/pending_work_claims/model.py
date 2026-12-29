"""Vocabulary for pending-work claims: labels, errors, work items, and the claim comment format."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
import re

CLAIM_LABEL = "claimed"
READY_LABEL = "ready-for-agent"
VERIFICATION_LABEL = "only-live-verification"  # legacy: a Live Verification Issue created before ADR 0249
OPERATOR_LABEL = "needs-operator-action"  # an operator step only the operator can perform, such as a sign-in
APPROVED_LABEL = "approved-action-pending"  # an approved action that complete-live-verification has not run yet
DEPLOYMENT_LABEL = "waiting-for-deployment"  # an issue whose part waits on a deployment complete-live-verification performs
SELECTIONS = (READY_LABEL, "open", VERIFICATION_LABEL, OPERATOR_LABEL, DEPLOYMENT_LABEL, APPROVED_LABEL)
CLAIM_ALL_SELECTIONS = (VERIFICATION_LABEL, OPERATOR_LABEL, DEPLOYMENT_LABEL, APPROVED_LABEL)  # claim every free match and refuse any --count, like omitted --count on queue selections
ORDERINGS = ("newest", "oldest")
THREAD_ID_MAX_LENGTH = 512
# T3 thread ids join encodeURIComponent-encoded non-empty parts with `:`. Unreserved characters
# and percent escapes are the only characters those parts can contain.
_THREAD_ID_CHAR = r"(?:[A-Za-z0-9._~!*'()-]|%[0-9A-Fa-f]{2})"
_THREAD_ID_BODY = rf"{_THREAD_ID_CHAR}+(?::{_THREAD_ID_CHAR}+)*"
THREAD_ID = re.compile(rf"(?=[^\n]{{1,{THREAD_ID_MAX_LENGTH}}}\Z){_THREAD_ID_BODY}")
CLAIM_MARKER = re.compile(
    rf"<!-- pending-work:claim thread=(?=[^\n]{{1,{THREAD_ID_MAX_LENGTH}}} claimed_at=)"
    rf"({_THREAD_ID_BODY}) claimed_at=(\S+) -->"
)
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


def referenced_numbers(item: Item) -> list[int]:
    """The whole `#n` references in an item's title or body, excluding its own number."""
    numbers = {int(match) for match in LINKED_ISSUE.findall(f"{item.title}\n{item.body}")}
    return sorted(number for number in numbers if number != item.number)


def _linked_issues(item: Item, lookup: Callable[[int], Item | None]) -> list[Item]:
    issues = []
    for number in referenced_numbers(item):
        linked = lookup(number)
        if linked is None or linked.kind != "issue" or linked.state != "open":
            continue
        if VERIFICATION_LABEL not in linked.labels:
            issues.append(linked)
    return issues


def _open_main_pr(item: Item) -> bool:
    return item.kind == "pr" and item.state == "open" and not item.is_draft and item.base == "main"


def group_members(
    item: Item,
    lookup: Callable[[int], Item | None],
    linking_prs: Iterable[Item] = (),
) -> list[Item]:
    """The linked group that travels together (ADR 0237 linked pair).

    A PR travels with the open non-Live-Verification issues its title or body names as a whole #n.
    An open non-Live-Verification issue travels with the open non-draft main-targeting PRs that name
    it, each together with its linked issues. A Live Verification Issue never travels (ADR 0242).
    """
    if item.kind == "pr":
        return [item, *_linked_issues(item, lookup)]
    if item.state != "open" or VERIFICATION_LABEL in item.labels:
        return [item]
    prs = sorted(
        (pr for pr in linking_prs if _open_main_pr(pr) and item.number in referenced_numbers(pr)),
        key=lambda pr: pr.number,
    )
    if not prs:
        return [item]
    members: dict[int, Item] = {item.number: item}
    for pr in prs:
        members.setdefault(pr.number, pr)
        for linked in _linked_issues(pr, lookup):
            members.setdefault(linked.number, linked)
    return [item, *(members[number] for number in sorted(members) if number != item.number)]
