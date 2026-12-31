"""Release claims: the owner's own release, and the operator's explicit named release or all claims.

An owner removes only a claim comment that names its own thread. An explicit request removes the
claims it names, or every claim when given no arguments, whatever their owner. Both delete the
claim comment first and the label last.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .github import GhClient, check_named
from .locks import LOCK_POLL_SECONDS, LOCK_WAIT_SECONDS, exclusive_lock
from .model import CLAIM_LABEL, USAGE, GhError, UsageError, claim_owner, parse_number_list


@dataclass(frozen=True)
class Named:
    issues: tuple[int, ...] = ()
    prs: tuple[int, ...] = ()
    all: bool = False


def parse_release_arguments(text: str) -> Named:
    """Parse no arguments (every claim) or `issues:<n,...> prs:<n,...>`. Mixed, repeated, or unknown tokens are refused."""
    tokens = re.sub(r":\s+", ":", text.strip()).split()
    if not tokens:
        return Named(all=True)
    issues: tuple[int, ...] = ()
    prs: tuple[int, ...] = ()
    seen: set[str] = set()
    for token in tokens:
        key, separator, value = token.partition(":")
        if not separator or key not in ("issues", "prs") or key in seen:
            raise UsageError(USAGE)
        seen.add(key)
        if key == "issues":
            issues = parse_number_list(value)
        else:
            prs = parse_number_list(value)
    if not issues and not prs:
        raise UsageError(USAGE)
    if set(issues) & set(prs):
        raise UsageError(f"an ID appears in both lists; each ID is one item. {USAGE}")
    return Named(issues=issues, prs=prs)


def release_own(
    gh: GhClient,
    *,
    thread_id: str,
    issues: tuple[int, ...],
    prs: tuple[int, ...],
    lock_path: Path,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> list[str]:
    """Release only the claims whose comment names this thread. Another thread's claim is left alone."""
    lines = []
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        for number in (*issues, *prs):
            own = [comment_id for comment_id, body in gh.comments(number) if claim_owner(body) == thread_id]
            if not own:
                lines.append(f"kept #{number}: no claim comment from this thread")
                continue
            try:
                for comment_id in own:
                    gh.delete_comment(comment_id)
                gh.remove_label(number, CLAIM_LABEL)
            except GhError as error:
                lines.append(f"failed #{number}: {error}")
                continue
            lines.append(f"released #{number}")
    return lines


def release_named(
    gh: GhClient,
    *,
    request: str,
    lock_path: Path,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> list[str]:
    """The operator's explicit release: the named items, or every claimed item with no arguments, whatever their owner."""
    named = parse_release_arguments(request)
    if named.all:
        return _release_all(gh, lock_path, wait_seconds, poll_seconds)
    check_named(gh, named.issues, named.prs)
    lines = []
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        for number in (*named.issues, *named.prs):
            item = gh.get_item(number)
            if item is None or not item.has_claim():
                lines.append(f"not claimed #{number}")
                continue
            try:
                _remove_claim(gh, number)
            except GhError as error:
                lines.append(f"failed #{number}: {error}")
                continue
            lines.append(f"released #{number} ({item.kind})")
    return lines


def _release_all(
    gh: GhClient,
    lock_path: Path,
    wait_seconds: float,
    poll_seconds: float,
) -> list[str]:
    """Release every claimed item whatever its owner, as the named release does for each item it names."""
    lines = []
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        for item in sorted(gh.items_with_claim(), key=lambda row: row.number):
            try:
                _remove_claim(gh, item.number)
            except GhError as error:
                lines.append(f"failed #{item.number}: {error}")
                continue
            lines.append(f"released #{item.number} ({item.kind})")
    return lines


def _remove_claim(gh: GhClient, number: int) -> None:
    """Claim comments first, then the label, so a crash in between leaves the item held."""
    for comment_id, body in gh.comments(number):
        if claim_owner(body) is not None:
            gh.delete_comment(comment_id)
    gh.remove_label(number, CLAIM_LABEL)
