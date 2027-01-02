"""Deterministic blocker-graph ranking over the local Conflict-Check Cache.

Computes reverse dependency fan-out from the union of open-to-open native ``blocked_by``
edges and line-oriented ``Blocked by: #N`` references (ignoring fenced code blocks) so
``list-operator-decisions`` queue mode can prioritize high-fan-out items without extra
GitHub calls or LLM graph estimation.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
from typing import Any

from .conflict_cache import (
    CACHE_LOCK_FILE,
    parse_instant,
    require_cache,
    require_cache_path,
)
from .locks import LOCK_POLL_SECONDS, LOCK_WAIT_SECONDS, exclusive_lock
from .model import CLAIM_LABEL, LINKED_ISSUE, UsageError

WAITING_ON_ISSUE_LABEL = "waiting-on-issue"
_BLOCKED_BY_LINE = re.compile(r"(?i)^[ \t]*(?:[-*][ \t]+)?\*{0,2}blocked by:?\*{0,2}[ \t]*(.+)$")
_FENCE_LINE = re.compile(r"^[ \t]*(`{3,}|~{3,})")


def _iter_unfenced_lines(body: str) -> list[str]:
    """Return body lines outside fenced Markdown code blocks."""
    lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    for line in body.splitlines():
        match = _FENCE_LINE.match(line)
        if match:
            marker = match.group(1)
            if fence_char is None:
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not line[match.end() :].strip():
                fence_char = None
                fence_len = 0
            continue
        if fence_char is None:
            lines.append(line)
    return lines


def _extract_graph(items: dict[str, dict[str, Any]]) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """Build deduplicated ``(blockers_of, dependents_of)`` adjacency maps over cached open items."""
    blockers_of: dict[int, set[int]] = defaultdict(set)
    dependents_of: dict[int, set[int]] = defaultdict(set)
    for key, row in items.items():
        dependent = int(key)
        for entry in row.get("blocked_by") or []:
            if str(entry.get("state", "")).upper() != "OPEN":
                continue
            blocker = int(entry["number"])
            if blocker != dependent and str(blocker) in items:
                blockers_of[dependent].add(blocker)
                dependents_of[blocker].add(dependent)
        for line in _iter_unfenced_lines(row.get("body") or ""):
            match = _BLOCKED_BY_LINE.match(line)
            if not match:
                continue
            for raw_num in LINKED_ISSUE.findall(match.group(1)):
                blocker = int(raw_num)
                if blocker != dependent and str(blocker) in items:
                    blockers_of[dependent].add(blocker)
                    dependents_of[blocker].add(dependent)
    return blockers_of, dependents_of


def _transitive_dependents(start: int, dependents_of: dict[int, set[int]]) -> set[int]:
    """Return every open item transitively blocked by ``start`` (cycle-safe, excluding ``start``)."""
    visited: set[int] = set()
    stack = list(dependents_of.get(start, ()))
    while stack:
        current = stack.pop()
        if current == start or current in visited:
            continue
        visited.add(current)
        stack.extend(dependents_of.get(current, ()))
    return visited


def rank_items(
    repo: str,
    *,
    labels: tuple[str, ...] = (),
    exclude_ids: tuple[int, ...] = (),
    cache_dir: Path | None = None,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Rank cached open items by transitive open dependents descending, tie-breaking oldest-first.

    ``labels`` filters to items carrying at least one requested label (excluding ``claimed``, which
    lives on GitHub). ``exclude_ids`` omits the given IDs from output candidates without removing
    them from the underlying dependency graph. Ties fall back to ``created_at`` ascending when
    every returned candidate has ``created_at``, otherwise to item ``number`` ascending.
    """
    if any(not label.strip() for label in labels):
        raise UsageError("--label must be non-empty")
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 1 for n in exclude_ids):
        raise UsageError("--exclude-ids must be a non-empty comma-separated list of positive integers")
    if len(set(exclude_ids)) != len(exclude_ids):
        raise UsageError("--exclude-ids must not contain duplicate IDs")
    wanted_labels = frozenset(label for label in labels if label != CLAIM_LABEL)
    excluded = frozenset(exclude_ids)
    cache_path = require_cache_path(repo, cache_dir)
    lock_path = cache_path.parent / CACHE_LOCK_FILE
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        cache_path, cache = require_cache(repo, cache_dir)
        items: dict[str, dict[str, Any]] = cache["items"]
        blockers_of, dependents_of = _extract_graph(items)
        rows: list[dict[str, Any]] = []
        for key, item in items.items():
            number = int(key)
            if number in excluded:
                continue
            item_labels = [label for label in item["labels"] if label != CLAIM_LABEL]
            if wanted_labels and not wanted_labels.intersection(item_labels):
                continue
            direct = sorted(dependents_of.get(number, ()))
            transitive = _transitive_dependents(number, dependents_of)
            solely_blocked = sorted(dep for dep in direct if blockers_of.get(dep) == {number})
            open_blockers = sorted(blockers_of.get(number, ()))
            rows.append(
                {
                    "number": number,
                    "kind": item["kind"],
                    "title": item["title"],
                    "url": item.get("url") or "",
                    "labels": item_labels,
                    "created_at": item.get("created_at"),
                    "direct_dependents": direct,
                    "direct_dependent_count": len(direct),
                    "transitive_dependent_count": len(transitive),
                    "solely_blocked_dependents": solely_blocked,
                    "open_blockers": open_blockers,
                    "has_waiting_on_issue": WAITING_ON_ISSUE_LABEL in item_labels,
                }
            )
    use_created_at = bool(rows) and all(isinstance(row["created_at"], str) for row in rows)
    tie_breaker = "created_at" if use_created_at else "number"
    if use_created_at:
        rows.sort(
            key=lambda row: (
                -row["transitive_dependent_count"],
                parse_instant(row["created_at"]),
                row["number"],
            )
        )
    else:
        rows.sort(key=lambda row: (-row["transitive_dependent_count"], row["number"]))
    return {
        "repo": repo,
        "cache_file": str(cache_path),
        "order": "transitive_dependents_desc_oldest_first",
        "tie_breaker": tie_breaker,
        "candidates": rows,
    }
