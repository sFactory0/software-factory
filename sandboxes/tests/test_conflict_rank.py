"""Tests for deterministic blocker-graph ranking over the Conflict-Check Cache."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.pending_work_claims import (
    CLAIM_LABEL,
    UsageError,
    cache_dir_for_repo,
    content_hash,
    main,
    rank_items,
    sync_cache,
)
from scripts.pending_work_claims.conflict_cache import CACHE_FILE_NAME, empty_cache, write_json_atomic


def _cached_item(
    number: int,
    *,
    kind: str = "issue",
    title: str | None = None,
    body: str = "",
    labels: list[str] | None = None,
    blocked_by: list[tuple[int, str]] | None = None,
    created_at: str | None = None,
    updated_at: str = "2027-01-01T10:00:00Z",
) -> dict:
    item = {
        "number": number,
        "kind": kind,
        "state": "OPEN",
        "title": title if title is not None else f"item {number}",
        "body": body,
        "labels": sorted(set(labels or [])),
        "updated_at": updated_at,
        "blocked_by": [{"number": n, "state": s} for n, s in (blocked_by or [])],
        "url": f"https://github.test/o/r/issues/{number}",
        "is_draft": False,
        "base_ref": "",
    }
    if created_at is not None:
        item["created_at"] = created_at
    item["content_hash"] = content_hash(item)
    return item


def _write_cache(cache_root: Path, repo: str, items: list[dict]) -> Path:
    cache = empty_cache(repo)
    for item in items:
        cache["items"][str(item["number"])] = item
    repo_dir = cache_dir_for_repo(repo, cache_root)
    cache_path = repo_dir / CACHE_FILE_NAME
    write_json_atomic(cache_path, cache)
    return cache_path


def test_rank_orders_by_transitive_dependents_and_keeps_waiting_on_issue_eligible(tmp_path: Path):
    items = [
        _cached_item(584, labels=["needs-operator"], created_at="2026-10-01T00:00:00Z"),
        _cached_item(723, labels=["needs-operator"], created_at="2026-11-01T00:00:00Z"),
        _cached_item(
            988,
            labels=["waiting-on-issue"],
            blocked_by=[(1075, "OPEN"), (1180, "OPEN")],
            created_at="2026-12-01T00:00:00Z",
        ),
        _cached_item(
            1075,
            labels=["needs-operator", "waiting-on-issue"],
            blocked_by=[(1177, "OPEN")],
            created_at="2026-12-10T00:00:00Z",
        ),
        _cached_item(1177, labels=["ready-for-agent"], created_at="2026-12-20T00:00:00Z"),
        _cached_item(
            1179,
            labels=["needs-operator", "waiting-on-issue", "waiting-for-deployment", CLAIM_LABEL],
            blocked_by=[(1177, "OPEN"), (9999, "CLOSED")],
            created_at="2026-12-28T00:00:00Z",
        ),
        _cached_item(
            1180,
            labels=["waiting-on-issue"],
            body="Blocked by: #1177, #1179\n",
            created_at="2026-12-29T00:00:00Z",
        ),
        _cached_item(
            1181,
            labels=["waiting-on-issue"],
            blocked_by=[(1179, "OPEN")],
            body="Blocked by: #1180\n",
            created_at="2026-12-30T00:00:00Z",
        ),
    ]
    _write_cache(tmp_path, "o/r", items)

    result = rank_items("o/r", labels=("needs-operator",), cache_dir=tmp_path)

    assert result["order"] == "transitive_dependents_desc_oldest_first"
    assert result["tie_breaker"] == "created_at"
    assert [row["number"] for row in result["candidates"]] == [1179, 1075, 584, 723]

    top = result["candidates"][0]
    assert top["direct_dependents"] == [1180, 1181]
    assert top["direct_dependent_count"] == 2
    assert top["transitive_dependent_count"] == 3  # 1180, 1181, 988 (via 1180)
    assert top["solely_blocked_dependents"] == []
    assert top["open_blockers"] == [1177]  # closed #9999 ignored
    assert top["has_waiting_on_issue"] is True
    assert CLAIM_LABEL not in top["labels"]

    second = result["candidates"][1]
    assert second["direct_dependents"] == [988]
    assert second["transitive_dependent_count"] == 1
    assert second["solely_blocked_dependents"] == []
    assert second["has_waiting_on_issue"] is True


def test_rank_handles_cycles_diamonds_deduplication_and_fenced_blocks(tmp_path: Path):
    items = [
        _cached_item(1, blocked_by=[(3, "OPEN")], body="```\nBlocked by: #5\n```\n"),
        _cached_item(2, blocked_by=[(1, "OPEN")], body="- **Blocked by:** #1\n"),
        _cached_item(3, blocked_by=[(1, "OPEN"), (2, "OPEN")], body="~~~\nBlocked by: #5\n~~~\n"),
        _cached_item(4, body="Blocked by: #2, #3, #4\n"),  # diamond + self-reference ignored
        _cached_item(5, labels=["needs-operator"]),
        _cached_item(6, body="Blocked by: #5"),
    ]
    _write_cache(tmp_path, "o/r", items)

    result = rank_items("o/r", cache_dir=tmp_path)
    by_num = {row["number"]: row for row in result["candidates"]}

    assert result["tie_breaker"] == "number"  # no created_at stored on these entries
    assert by_num[1]["direct_dependents"] == [2, 3]
    assert by_num[1]["transitive_dependent_count"] == 3  # 2, 3, 4 (never counts 1 itself)
    assert by_num[5]["direct_dependents"] == [6]  # fenced mentions in #1 and #3 ignored
    assert by_num[5]["solely_blocked_dependents"] == [6]
    assert by_num[4]["open_blockers"] == [2, 3]  # self-reference #4 ignored


def test_rank_tie_breaks_by_created_at_when_present_and_ignores_created_at_in_hash(tmp_path: Path):
    first = _cached_item(10, labels=["needs-operator"], created_at="2026-12-05T00:00:00Z")
    second = _cached_item(20, labels=["needs-operator"], created_at="2026-12-01T00:00:00Z")
    without_ts = _cached_item(10, labels=["needs-operator"])
    assert first["content_hash"] == without_ts["content_hash"]

    _write_cache(tmp_path, "o/r", [first, second])
    result = rank_items("o/r", labels=("needs-operator",), cache_dir=tmp_path)
    assert result["tie_breaker"] == "created_at"
    assert [row["number"] for row in result["candidates"]] == [20, 10]


def test_rank_falls_back_to_number_when_created_at_partially_missing(tmp_path: Path):
    items = [
        _cached_item(10, labels=["needs-operator"], created_at="2026-12-05T00:00:00Z"),
        _cached_item(20, labels=["needs-operator"]),  # pre-existing cache entry without created_at
    ]
    _write_cache(tmp_path, "o/r", items)

    result = rank_items("o/r", cache_dir=tmp_path)
    assert result["tie_breaker"] == "number"
    assert [row["number"] for row in result["candidates"]] == [10, 20]


def test_rank_cli_filters_excludes_and_validates(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert main(["conflict-cache", "rank", "--repo", "o/r"], environ={}, cache_dir=tmp_path) == 2
    assert "conflict-cache sync" in capsys.readouterr().err

    _write_cache(
        tmp_path,
        "o/r",
        [
            _cached_item(1, labels=["needs-operator"], created_at="2026-01-01T00:00:00Z"),
            _cached_item(2, labels=["needs-operator"], body="Blocked by: #1", created_at="2026-01-02T00:00:00Z"),
            _cached_item(3, labels=["ready-for-agent"], body="Blocked by: #2", created_at="2026-01-03T00:00:00Z"),
        ],
    )

    code = main(
        ["conflict-cache", "rank", "--repo", "o/r", "--label", "needs-operator", "--exclude-ids", "1"],
        environ={},
        cache_dir=tmp_path,
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["number"] for row in payload["candidates"]] == [2]
    # Excluding #1 omits it from candidates without removing it from #2's graph edge
    assert payload["candidates"][0]["open_blockers"] == [1]

    bad = main(
        ["conflict-cache", "rank", "--repo", "o/r", "--exclude-ids", "1,1"],
        environ={},
        cache_dir=tmp_path,
    )
    assert bad == 2
    assert "duplicate" in capsys.readouterr().err

    with pytest.raises(UsageError, match="--label"):
        rank_items("o/r", labels=("   ",), cache_dir=tmp_path)


def test_sync_stores_created_at_without_affecting_content_hash(tmp_path: Path):
    class FakeGh:
        def graphql(self, query: str, variables: dict | None = None) -> dict:
            if "issues(" in query:
                return {
                    "repository": {
                        "issues": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [
                                {
                                    "number": 7,
                                    "state": "OPEN",
                                    "title": "t",
                                    "body": "",
                                    "url": "https://github.test/o/r/issues/7",
                                    "createdAt": "2026-12-01T00:00:00Z",
                                    "updatedAt": "2026-12-02T00:00:00Z",
                                    "labels": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"name": "needs-operator"}]},
                                    "blockedBy": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []},
                                }
                            ],
                        },
                        "latestIssue": {"nodes": [{"updatedAt": "2026-12-02T00:00:00Z"}]},
                        "latestPr": {"nodes": []},
                    },
                    "rateLimit": {"cost": 1, "remaining": 4999},
                }
            return {
                "repository": {"pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}},
                "rateLimit": {"cost": 1, "remaining": 4998},
            }

    sync_cache(FakeGh(), repo="o/r", cache_dir=tmp_path)
    result = rank_items("o/r", cache_dir=tmp_path)
    assert result["tie_breaker"] == "created_at"
    assert result["candidates"][0]["created_at"] == "2026-12-01T00:00:00Z"
