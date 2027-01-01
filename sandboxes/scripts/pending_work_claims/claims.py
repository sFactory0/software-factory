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
    CLAIM_LABEL,
    APPROVED_LABEL,
    DEPLOYMENT_LABEL,
    DEPLOY_SELECTION,
    ORDERINGS,
    READY_LABEL,
    READY_OR_DEPLOY_SELECTION,
    SELECTIONS,
    USAGE,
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
    exclude_ids: tuple[int, ...] = (),
    dry_run: bool = False,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Claim the `order`-first `count` free work items, or every free match when `count` is omitted. Claimed items take no slot; held items are reported only.

    `exclude_ids` skips unique positive integer IDs (and any linked group containing one) without reporting them in
    `held`. `order` is `newest` (default) or `oldest`. `--select open` accepts any open state label and is what
    complete-pending-work uses for its triage-and-delivery rounds. `--select deploy` stays deploy-set-only: open
    issues labeled `waiting-for-deployment` and open items labeled `approved-action-pending`, ready or blocked
    (never plain `ready-for-agent`). Helper-only `--select ready-or-deploy` is the union of `ready-for-agent` and
    `deploy`.
    PRs are considered before issues so a labeled linked issue joins its PR's group for `--select deploy`. An explicit
    `count` must be a positive integer for every selection and caps the selected grouped work items.
    """
    if select not in SELECTIONS:
        raise UsageError(f"--select must be one of {', '.join(SELECTIONS)}")
    if order not in ORDERINGS:
        raise UsageError(f"--order must be one of {', '.join(ORDERINGS)}")
    if count is not None and count < 1:
        raise UsageError("--count must be a positive integer")
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 1 for n in exclude_ids):
        raise UsageError("--exclude-ids must be a non-empty comma-separated list of positive integers")
    if len(set(exclude_ids)) != len(exclude_ids):
        raise UsageError("--exclude-ids must not contain duplicate IDs")
    excluded = frozenset(exclude_ids)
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
        if select == DEPLOY_SELECTION:
            eligible.sort(key=lambda row: row.kind != "pr")  # PRs first, so a labeled linked issue joins its PR's group
        held = [item.number for item in eligible if item.has_claim() and item.number not in excluded]
        claimed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        taken: set[int] = set()
        failed_members: set[int] = set()
        for item in eligible:
            if count is not None and len(claimed) >= count:
                break
            if item.number in excluded or item.has_claim() or item.number in taken or item.number in failed_members:
                continue
            members = [item]
            try:
                members = group_members(item, by_number.get, open_prs)
                if any(member.number in excluded for member in members):
                    continue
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


def _ineligibility_reason(item: Item, select: str) -> str:
    if select == READY_LABEL:
        return "missing label ready-for-agent"
    if select == DEPLOY_SELECTION:
        if item.kind == "pr" and DEPLOYMENT_LABEL in item.labels:
            return "waiting-for-deployment applies to issues only, not pull requests"
        return "not eligible for deploy phase (needs waiting-for-deployment issue or approved-action-pending item)"
    if select == READY_OR_DEPLOY_SELECTION:
        if item.kind == "pr" and DEPLOYMENT_LABEL in item.labels:
            return "waiting-for-deployment applies to issues only, not pull requests"
        return (
            "not eligible for ready-or-deploy selection (needs ready-for-agent, waiting-for-deployment issue, "
            "or approved-action-pending item)"
        )
    return f"not eligible for selection '{select}'"


def claim_ids(
    gh: GhClient,
    *,
    thread_id: str,
    select: str,
    ids: tuple[int, ...],
    claimed_at: datetime,
    lock_path: Path,
    max_ids: int | None = None,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Validate and atomically claim explicit IDs for `select`; refuse all on any pre-claim failure.

    An optional positive `max_ids` refuses a request with more IDs than its cap before taking the lock or writing,
    so callers such as complete-pending-work can bound targeted work while list-operator-decisions keeps its
    larger chunked requests.
    """
    if select not in SELECTIONS:
        raise UsageError(f"--select must be one of {', '.join(SELECTIONS)}")
    if not ids or any(not isinstance(n, int) or isinstance(n, bool) or n < 1 for n in ids):
        raise UsageError("--ids must be a non-empty comma-separated list of positive integers")
    if len(set(ids)) != len(ids):
        raise UsageError("--ids must not contain duplicate IDs")
    if max_ids is not None:
        if max_ids < 1:
            raise UsageError("--max-ids must be a positive integer")
        if len(ids) > max_ids:
            raise UsageError(f"--ids accepts at most {max_ids} IDs")
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        try:
            open_items = gh.open_items()
        except Exception as error:
            return {
                "select": select,
                "ids": list(ids),
                "claimed": [],
                "held": [],
                "failed": [{"number": n, "error": str(error)} for n in ids],
                "refused": [],
            }
        by_number = {item.number: item for item in open_items}
        open_prs = [item for item in open_items if item.kind == "pr"]
        held: set[int] = set()
        refused: list[dict[str, Any]] = []
        plans: list[tuple[Item, list[Item]]] = []
        for number in ids:
            try:
                current = gh.get_item(number)
            except Exception as error:
                return {
                    "select": select,
                    "ids": list(ids),
                    "claimed": [],
                    "held": [],
                    "failed": [{"number": number, "error": str(error)}],
                    "refused": [],
                }
            if current is None:
                refused.append({"number": number, "kind": None, "reason": "not found"})
                continue
            if current.state != "open":
                refused.append({"number": number, "kind": current.kind, "reason": "closed"})
                continue
            if current.kind == "pr" and current.is_draft:
                refused.append({"number": number, "kind": current.kind, "reason": "draft pull request"})
                continue
            if current.kind == "pr" and current.base != "main":
                refused.append(
                    {"number": number, "kind": current.kind, "reason": f"pull request targets '{current.base}', not 'main'"}
                )
                continue
            if current.has_claim():
                held.add(number)
                refused.append({"number": number, "kind": current.kind, "reason": "already claimed"})
                continue
            if not _eligible(current, select):
                refused.append({"number": number, "kind": current.kind, "reason": _ineligibility_reason(current, select)})
                continue
            members = group_members(current, by_number.get, open_prs)
            claimed_partners = [member.number for member in members[1:] if member.has_claim()]
            if claimed_partners:
                held.add(number)
                held.update(claimed_partners)
                refused.append(
                    {
                        "number": number,
                        "kind": current.kind,
                        "reason": f"linked #{', #'.join(map(str, claimed_partners))} already claimed",
                    }
                )
                continue
            plans.append((current, members))
        if refused:
            return {
                "select": select,
                "ids": list(ids),
                "claimed": [],
                "held": sorted(held),
                "failed": [],
                "refused": refused,
            }
        claimed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        taken: set[int] = set()
        failed_members: set[int] = set()
        for item, members in plans:
            if item.number in taken:
                continue
            to_claim = [member for member in members if member.number not in taken]
            if any(member.number in failed_members for member in to_claim):
                failed.append({"number": item.number, "error": "shared linked group failed"})
                continue
            try:
                claim_group(gh, to_claim, thread_id, claimed_at)
            except Exception as error:
                failed.append({"number": item.number, "error": str(error)})
                failed_members.update(member.number for member in to_claim)
                continue
            claimed.append(_summary(item, to_claim[1:]))
            taken.update(member.number for member in to_claim)
    return {
        "select": select,
        "ids": list(ids),
        "claimed": claimed,
        "held": [],
        "failed": failed,
        "refused": [],
    }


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
    if select == READY_OR_DEPLOY_SELECTION:
        return _eligible(item, READY_LABEL) or _eligible(item, DEPLOY_SELECTION)
    if select == DEPLOY_SELECTION:
        if APPROVED_LABEL in item.labels:
            return True
        return item.kind == "issue" and DEPLOYMENT_LABEL in item.labels
    if select == READY_LABEL:
        return READY_LABEL in item.labels
    return True


def _summary(item: Item, linked: list[Item]) -> dict[str, Any]:
    return {
        "kind": item.kind,
        "number": item.number,
        "title": item.title,
        "url": item.url,
        "linked_issues": [member.number for member in linked if member.kind == "issue"],
        "linked_prs": [member.number for member in linked if member.kind == "pr"],
    }
