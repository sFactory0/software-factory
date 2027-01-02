"""GraphQL cold-start and delta-sync for the local Conflict-Check Cache.

``updatedAt`` drives only the GraphQL delta-sync cursor; pair invalidation keys on ``content_hash``
(excluding ``claimed`` and comments) so claim/release churn never enters agent context or
invalidates checked pairs. Live verification on 2027-01-02 confirmed adding a native blocking edge
(``BlockingAddedEvent``) does not always bump ``updatedAt`` on the linked issue (``#1181``), so
delta-sync propagates state changes for known blockers and ``--refresh`` rebuilds the cache in full.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .conflict_cache import (
    CACHE_FILE_NAME,
    CACHE_LOCK_FILE,
    cache_dir_for_repo,
    canonical_blocked_by,
    content_hash,
    empty_cache,
    load_cache,
    parse_instant,
    prune_pairs_for,
    split_repo,
    write_json_atomic,
)
from .github import GhClient
from .locks import LOCK_POLL_SECONDS, LOCK_WAIT_SECONDS, exclusive_lock

_ITEM_FIELDS = """
number
state
title
body
url
createdAt
updatedAt
labels(first: 20) {
  pageInfo { hasNextPage endCursor }
  nodes { name }
}
"""
_ISSUE_COLD_QUERY = f"""
query($owner: String!, $name: String!, $after: String, $includeLatest: Boolean!) {{
  repository(owner: $owner, name: $name) {{
    issues(first: 100, states: OPEN, orderBy: {{field: UPDATED_AT, direction: ASC}}, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{
        {_ITEM_FIELDS}
        blockedBy(first: 20) {{
          pageInfo {{ hasNextPage endCursor }}
          nodes {{ number state }}
        }}
      }}
    }}
    latestIssue: issues(first: 1, orderBy: {{field: UPDATED_AT, direction: DESC}}) @include(if: $includeLatest) {{
      nodes {{ updatedAt }}
    }}
    latestPr: pullRequests(first: 1, orderBy: {{field: UPDATED_AT, direction: DESC}}) @include(if: $includeLatest) {{
      nodes {{ updatedAt }}
    }}
  }}
  rateLimit {{ cost remaining }}
}}
"""
_ISSUE_DELTA_QUERY = f"""
query($owner: String!, $name: String!, $since: DateTime!, $after: String) {{
  repository(owner: $owner, name: $name) {{
    issues(first: 100, filterBy: {{since: $since}}, orderBy: {{field: UPDATED_AT, direction: ASC}}, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{
        {_ITEM_FIELDS}
        blockedBy(first: 20) {{
          pageInfo {{ hasNextPage endCursor }}
          nodes {{ number state }}
        }}
      }}
    }}
  }}
  rateLimit {{ cost remaining }}
}}
"""
_PR_COLD_QUERY = f"""
query($owner: String!, $name: String!, $after: String) {{
  repository(owner: $owner, name: $name) {{
    pullRequests(first: 100, states: OPEN, orderBy: {{field: UPDATED_AT, direction: DESC}}, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{
        {_ITEM_FIELDS}
        isDraft
        baseRefName
      }}
    }}
  }}
  rateLimit {{ cost remaining }}
}}
"""
_PR_DELTA_QUERY = f"""
query($owner: String!, $name: String!, $after: String) {{
  repository(owner: $owner, name: $name) {{
    pullRequests(first: 100, orderBy: {{field: UPDATED_AT, direction: DESC}}, after: $after) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{
        {_ITEM_FIELDS}
        isDraft
        baseRefName
      }}
    }}
  }}
  rateLimit {{ cost remaining }}
}}
"""
_ISSUE_LABELS_PAGE = """
query($owner: String!, $name: String!, $number: Int!, $after: String!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      labels(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { name } }
    }
  }
  rateLimit { cost remaining }
}
"""
_PR_LABELS_PAGE = """
query($owner: String!, $name: String!, $number: Int!, $after: String!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      labels(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { name } }
    }
  }
  rateLimit { cost remaining }
}
"""
_ISSUE_BLOCKED_BY_PAGE = """
query($owner: String!, $name: String!, $number: Int!, $after: String!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      blockedBy(first: 100, after: $after) { pageInfo { hasNextPage endCursor } nodes { number state } }
    }
  }
  rateLimit { cost remaining }
}
"""


def _record_rate(stats: dict[str, Any], data: dict[str, Any]) -> None:
    rate = data.get("rateLimit")
    if isinstance(rate, dict):
        stats["rate_limit_cost"] += int(rate.get("cost") or 0)
        if rate.get("remaining") is not None:
            stats["rate_limit_remaining"] = int(rate["remaining"])


def _fetch_remaining_labels(
    gh: GhClient, owner: str, name: str, *, kind: str, number: int, after: str, stats: dict[str, Any]
) -> list[str]:
    query = _ISSUE_LABELS_PAGE if kind == "issue" else _PR_LABELS_PAGE
    field = "issue" if kind == "issue" else "pullRequest"
    names: list[str] = []
    cursor: str | None = after
    while cursor:
        data = gh.graphql(query, {"owner": owner, "name": name, "number": number, "after": cursor})
        _record_rate(stats, data)
        node = (data.get("repository") or {}).get(field)
        if not node:
            break
        conn = node.get("labels") or {}
        names.extend(entry["name"] for entry in conn.get("nodes") or [])
        page_info = conn.get("pageInfo") or {}
        cursor = page_info.get("endCursor") if page_info.get("hasNextPage") else None
    return names


def _fetch_remaining_blocked_by(
    gh: GhClient, owner: str, name: str, *, number: int, after: str, stats: dict[str, Any]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = after
    while cursor:
        data = gh.graphql(_ISSUE_BLOCKED_BY_PAGE, {"owner": owner, "name": name, "number": number, "after": cursor})
        _record_rate(stats, data)
        node = (data.get("repository") or {}).get("issue")
        if not node:
            break
        conn = node.get("blockedBy") or {}
        rows.extend({"number": entry["number"], "state": entry["state"]} for entry in conn.get("nodes") or [])
        page_info = conn.get("pageInfo") or {}
        cursor = page_info.get("endCursor") if page_info.get("hasNextPage") else None
    return rows


def _normalize_node(
    gh: GhClient, owner: str, name: str, node: dict[str, Any], *, kind: str, stats: dict[str, Any]
) -> dict[str, Any]:
    number = int(node["number"])
    state = str(node["state"]).upper()
    labels_conn = node.get("labels") or {}
    labels = [entry["name"] for entry in labels_conn.get("nodes") or []]
    labels_page = labels_conn.get("pageInfo") or {}
    if state == "OPEN" and labels_page.get("hasNextPage") and labels_page.get("endCursor"):
        labels.extend(
            _fetch_remaining_labels(
                gh, owner, name, kind=kind, number=number, after=labels_page["endCursor"], stats=stats
            )
        )
    blocked_by: list[dict[str, Any]] = []
    if kind == "issue":
        blocked_conn = node.get("blockedBy") or {}
        blocked_by = [{"number": entry["number"], "state": entry["state"]} for entry in blocked_conn.get("nodes") or []]
        blocked_page = blocked_conn.get("pageInfo") or {}
        if state == "OPEN" and blocked_page.get("hasNextPage") and blocked_page.get("endCursor"):
            blocked_by.extend(
                _fetch_remaining_blocked_by(
                    gh, owner, name, number=number, after=blocked_page["endCursor"], stats=stats
                )
            )
    item = {
        "number": number,
        "kind": kind,
        "state": state,
        "title": node.get("title") or "",
        "body": node.get("body") or "",
        "labels": sorted(set(labels)),
        "updated_at": str(node["updatedAt"]),
        "blocked_by": canonical_blocked_by(blocked_by),
        "url": node.get("url") or "",
        "is_draft": bool(node.get("isDraft", False)) if kind == "pr" else False,
        "base_ref": (node.get("baseRefName") or "") if kind == "pr" else "",
    }
    if node.get("createdAt") is not None:
        item["created_at"] = str(node["createdAt"])
    item["content_hash"] = content_hash(item)
    return item


def _max_cursor(current: str | None, candidate: str | None) -> str | None:
    if not candidate:
        return current
    if current is None or parse_instant(candidate) > parse_instant(current):
        return candidate
    return current


def _apply_item(cache: dict[str, Any], item: dict[str, Any], stats: dict[str, Any], state_changes: dict[int, str]) -> None:
    key = str(item["number"])
    existing = cache["items"].get(key)
    if item["state"] != "OPEN":
        if existing is not None:
            del cache["items"][key]
            prune_pairs_for(cache["checked_pairs"], item["number"])
            stats["closed_pruned"] += 1
        else:
            stats["ignored_non_content"] += 1
        if item["kind"] == "issue":
            state_changes[item["number"]] = item["state"]
        return
    if existing is None:
        cache["items"][key] = item
        stats["content_changes"] += 1
        if item["kind"] == "issue":
            state_changes[item["number"]] = "OPEN"
        return
    if existing["content_hash"] == item["content_hash"]:
        existing["updated_at"] = item["updated_at"]
        existing["labels"] = item["labels"]
        if item.get("created_at") is not None:
            existing["created_at"] = item["created_at"]
        stats["ignored_non_content"] += 1
        return
    cache["items"][key] = item
    prune_pairs_for(cache["checked_pairs"], item["number"])
    stats["content_changes"] += 1
    if existing["state"] != item["state"] and item["kind"] == "issue":
        state_changes[item["number"]] = item["state"]


def _propagate_blocker_states(cache: dict[str, Any], state_changes: dict[int, str], stats: dict[str, Any]) -> None:
    if not state_changes:
        return
    for row in cache["items"].values():
        if row["kind"] != "issue" or not row.get("blocked_by"):
            continue
        changed = False
        updated = []
        for entry in row["blocked_by"]:
            new_state = state_changes.get(int(entry["number"]))
            if new_state and new_state != entry["state"]:
                updated.append({"number": int(entry["number"]), "state": new_state})
                changed = True
            else:
                updated.append(entry)
        if changed:
            row["blocked_by"] = canonical_blocked_by(updated)
            new_hash = content_hash(row)
            if new_hash != row["content_hash"]:
                row["content_hash"] = new_hash
                prune_pairs_for(cache["checked_pairs"], row["number"])
                stats["content_changes"] += 1


def _sync_issues(
    gh: GhClient,
    owner: str,
    name: str,
    cache: dict[str, Any],
    *,
    cold: bool,
    stats: dict[str, Any],
    state_changes: dict[int, str],
) -> None:
    after: str | None = None
    first = True
    since = None if cold else cache["issue_cursor"]
    if since is None:
        cold = True
    while True:
        if cold:
            data = gh.graphql(_ISSUE_COLD_QUERY, {"owner": owner, "name": name, "after": after, "includeLatest": first})
        else:
            data = gh.graphql(_ISSUE_DELTA_QUERY, {"owner": owner, "name": name, "since": since, "after": after})
        _record_rate(stats, data)
        repo_data = data.get("repository") or {}
        if cold and first:
            latest_issue = (repo_data.get("latestIssue") or {}).get("nodes") or []
            latest_pr = (repo_data.get("latestPr") or {}).get("nodes") or []
            if latest_issue and cache["issue_cursor"] is None:
                cache["issue_cursor"] = latest_issue[0]["updatedAt"]
            if latest_pr and cache["pr_cursor"] is None:
                cache["pr_cursor"] = latest_pr[0]["updatedAt"]
        conn = repo_data.get("issues") or {}
        for node in conn.get("nodes") or []:
            stats["fetched_issues"] += 1
            item = _normalize_node(gh, owner, name, node, kind="issue", stats=stats)
            cache["issue_cursor"] = _max_cursor(cache["issue_cursor"], item["updated_at"])
            _apply_item(cache, item, stats, state_changes)
        page_info = conn.get("pageInfo") or {}
        first = False
        if not (page_info.get("hasNextPage") and page_info.get("endCursor")):
            break
        after = page_info["endCursor"]


def _sync_prs(
    gh: GhClient,
    owner: str,
    name: str,
    cache: dict[str, Any],
    *,
    cold: bool,
    stats: dict[str, Any],
    state_changes: dict[int, str],
) -> None:
    after: str | None = None
    pr_cursor = None if cold else cache["pr_cursor"]
    if pr_cursor is None:
        cold = True
    pr_cursor_dt = parse_instant(pr_cursor) if pr_cursor else None
    new_cursor = cache["pr_cursor"]
    while True:
        query = _PR_COLD_QUERY if cold else _PR_DELTA_QUERY
        data = gh.graphql(query, {"owner": owner, "name": name, "after": after})
        _record_rate(stats, data)
        conn = (data.get("repository") or {}).get("pullRequests") or {}
        stop = False
        for node in conn.get("nodes") or []:
            updated_at = str(node["updatedAt"])
            if pr_cursor_dt is not None and parse_instant(updated_at) < pr_cursor_dt:
                stop = True
                break
            stats["fetched_prs"] += 1
            item = _normalize_node(gh, owner, name, node, kind="pr", stats=stats)
            new_cursor = _max_cursor(new_cursor, item["updated_at"])
            _apply_item(cache, item, stats, state_changes)
        if stop:
            break
        page_info = conn.get("pageInfo") or {}
        if not (page_info.get("hasNextPage") and page_info.get("endCursor")):
            break
        after = page_info["endCursor"]
    cache["pr_cursor"] = new_cursor


def sync_cache(
    gh: GhClient,
    *,
    repo: str,
    cache_dir: Path | None = None,
    refresh: bool = False,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Cold-start or delta-sync the local Conflict-Check Cache and return a compact summary (no bodies)."""
    owner, name = split_repo(repo)
    repo_dir = cache_dir_for_repo(repo, cache_dir)
    repo_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    repo_dir.chmod(0o700)
    cache_path = repo_dir / CACHE_FILE_NAME
    lock_path = repo_dir / CACHE_LOCK_FILE
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        loaded = None if refresh else load_cache(cache_path, repo)
        cold = loaded is None
        rebuilt = cold and cache_path.exists()
        cache = empty_cache(repo) if cold else loaded
        stats: dict[str, Any] = {
            "fetched_issues": 0,
            "fetched_prs": 0,
            "content_changes": 0,
            "ignored_non_content": 0,
            "closed_pruned": 0,
            "rate_limit_cost": 0,
            "rate_limit_remaining": None,
        }
        state_changes: dict[int, str] = {}
        issue_cold = cold or cache["issue_cursor"] is None
        pr_cold = cold or cache["pr_cursor"] is None
        _sync_issues(gh, owner, name, cache, cold=issue_cold, stats=stats, state_changes=state_changes)
        _sync_prs(gh, owner, name, cache, cold=pr_cold, stats=stats, state_changes=state_changes)
        if not cold:
            _propagate_blocker_states(cache, state_changes, stats)
        write_json_atomic(cache_path, cache)
    return {
        "repo": repo,
        "cache_file": str(cache_path),
        "mode": "cold" if cold else "delta",
        "rebuilt": rebuilt,
        "open_items": len(cache["items"]),
        "checked_pairs": len(cache["checked_pairs"]),
        **stats,
    }
