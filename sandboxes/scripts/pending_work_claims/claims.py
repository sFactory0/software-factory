"""Claim the newest or oldest free pending-work items, or named items, under the sandbox claim lock.

A claim writes the label first and the claim comment second. A failed step undoes the group's
writes; if the undo itself fails, the label stays on, so the item stays held.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from .github import GhClient, check_named
from .locks import LOCK_POLL_SECONDS, LOCK_WAIT_SECONDS, exclusive_lock
from .model import (
    CLAIM_ALL_SELECTIONS,
    CLAIM_LABEL,
    APPROVED_LABEL,
    DEPLOYMENT_LABEL,
    OPERATOR_LABEL,
    ORDERINGS,
    READY_LABEL,
    SELECTIONS,
    USAGE,
    VERIFICATION_LABEL,
    ClaimError,
    GhError,
    Item,
    UsageError,
    claim_comment,
    group_members,
)


def walk(
    gh: GhClient,
    *,
    thread_id: str,
    select: str,
    count: int | None = None,
    claimed_at: datetime,
    lock_path: Path,
    order: str = "newest",
    dry_run: bool = False,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Claim the `order`-first `count` free work items, or every free match when `count` is omitted. Claimed items take no slot; held items are reported only.

    `order` is `newest` (default) or `oldest`. Selecting legacy Live Verification Issues, issues labeled
    `waiting-for-deployment`, the items labeled `needs-operator-action`, or the items labeled `approved-action-pending`
    claims every free one, so it takes no `count`. An explicit `count` must be a positive integer.
    """
    if select not in SELECTIONS:
        raise UsageError(f"--select must be one of {', '.join(SELECTIONS)}")
    if order not in ORDERINGS:
        raise UsageError(f"--order must be one of {', '.join(ORDERINGS)}")
    if select in CLAIM_ALL_SELECTIONS:
        if count is not None:
            raise UsageError(f"--select {select} claims every free item; it takes no --count")
    elif count is not None and count < 1:
        raise UsageError("--count must be a positive integer")
    lock = nullcontext() if dry_run else exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds)
    with lock:
        items = gh.open_items()
        by_number = {item.number: item for item in items}
        open_prs = [item for item in items if item.kind == "pr"]
        eligible = sorted(
            (item for item in items if _eligible(item, select)),
            key=lambda row: row.created_at,
            reverse=order == "newest",
        )
        if select in (OPERATOR_LABEL, APPROVED_LABEL):
            eligible.sort(key=lambda row: row.kind != "pr")  # PRs first, so a labeled linked issue joins its PR's group
        held = [item.number for item in eligible if item.has_claim()]
        claimed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        taken: set[int] = set()
        failed_members: set[int] = set()
        for item in eligible:
            if count is not None and len(claimed) >= count:
                break
            if item.has_claim() or item.number in taken or item.number in failed_members:
                continue
            members = [item]
            try:
                members = group_members(item, by_number.get, open_prs)
                if count is None:  # claiming every match: this run's own earlier claim of a shared issue holds nothing back
                    members = [member for member in members if member.number not in taken]
                if any(member.has_claim() or member.number in taken for member in members):
                    held.append(item.number)
                    continue
                summary = _summary(item, members[1:])
                if not dry_run:
                    claim_group(gh, members, thread_id, claimed_at)
            except Exception as error:
                failed.append({"number": item.number, "error": str(error)})
                failed_members.update(member.number for member in members)
                continue
            claimed.append(summary)
            taken.update(member.number for member in members)
    return {
        "select": select,
        "count": count,
        "order": order,
        "dry_run": dry_run,
        "claimed": claimed,
        "held": held,
        "failed": failed,
    }


def claim_named(
    gh: GhClient,
    *,
    thread_id: str,
    issues: tuple[int, ...],
    prs: tuple[int, ...],
    claimed_at: datetime,
    lock_path: Path,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> list[str]:
    """Claim the named items, holding each that is already claimed. Refuses wrong types before any write."""
    if not issues and not prs:
        raise UsageError(USAGE)
    check_named(gh, issues, prs)
    lines = []
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        try:
            open_items = gh.open_items()
        except Exception as error:
            return [f"failed #{number}: {error}" for number in (*issues, *prs)]
        by_number = {item.number: item for item in open_items}
        open_prs = [item for item in open_items if item.kind == "pr"]
        taken: set[int] = set()
        for number in (*issues, *prs):
            try:
                current = gh.get_item(number)
                if current is None:
                    lines.append(f"failed #{number}: not found")
                    continue
                members = group_members(current, by_number.get, open_prs)
                if any(member.has_claim() or member.number in taken for member in members):
                    lines.append(f"held #{number}: already claimed")
                    continue
                claim_group(gh, members, thread_id, claimed_at)
            except Exception as error:
                lines.append(f"failed #{number}: {error}")
                continue
            taken.update(member.number for member in members)
            lines.append(f"claimed #{number}")
    return lines


def claim_group(gh: GhClient, members: list[Item], thread_id: str, claimed_at: datetime) -> None:
    """Label, then comment, each member. Any failure undoes this group's writes before raising."""
    written: list[list[int | None]] = []
    try:
        for member in members:
            gh.add_label(member.number, CLAIM_LABEL)
            written.append([member.number, None])
            written[-1][1] = gh.post_comment(member.number, claim_comment(thread_id, claimed_at))
    except Exception as error:
        leftover = []
        for number, comment_id in reversed(written):
            try:
                if comment_id is not None:
                    gh.delete_comment(comment_id)
                gh.remove_label(number, CLAIM_LABEL)
            except Exception:
                leftover.append(number)
        note = f"; rollback incomplete, still labeled #{', #'.join(map(str, leftover))}" if leftover else ""
        failure = GhError if isinstance(error, GhError) else ClaimError
        raise failure(f"{error}{note}") from None


def _eligible(item: Item, select: str) -> bool:
    if item.state != "open":
        return False
    if item.kind == "pr" and (item.is_draft or item.base != "main"):
        return False
    verification = item.kind == "issue" and VERIFICATION_LABEL in item.labels
    if verification or select == VERIFICATION_LABEL:
        return verification and select == VERIFICATION_LABEL
    if select == DEPLOYMENT_LABEL:
        return item.kind == "issue" and DEPLOYMENT_LABEL in item.labels
    if select == OPERATOR_LABEL:
        return OPERATOR_LABEL in item.labels
    if select == APPROVED_LABEL:
        return APPROVED_LABEL in item.labels
    return select != READY_LABEL or READY_LABEL in item.labels


def _summary(item: Item, linked: list[Item]) -> dict[str, Any]:
    return {
        "kind": item.kind,
        "number": item.number,
        "title": item.title,
        "url": item.url,
        "linked_issues": [member.number for member in linked if member.kind == "issue"],
        "linked_prs": [member.number for member in linked if member.kind == "pr"],
    }
