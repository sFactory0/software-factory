"""Tests for the GraphQL delta-sync Conflict-Check Cache and its CLI subcommands."""

from __future__ import annotations

import json
from pathlib import Path
import stat
import subprocess
import threading

import pytest

from scripts.pending_work_claims import (
    CLAIM_LABEL,
    GhError,
    UsageError,
    build_index,
    cache_dir_for_repo,
    content_hash,
    main,
    mark_checked,
    search_items,
    show_items,
    sync_cache,
)
from scripts.pending_work_claims.github import GhClient


def _issue_node(
    number: int, *, state: str = "OPEN", title: str | None = None, body: str = "",
    labels: list[str] | None = None, updated_at: str = "2027-01-01T10:00:00Z",
    blocked_by: list[tuple[int, str]] | None = None,
    labels_pages: list[list[str]] | None = None,
    blocked_pages: list[list[tuple[int, str]]] | None = None,
) -> dict:
    return {
        "number": number, "state": state, "title": title if title is not None else f"issue {number}",
        "body": body, "url": f"https://github.test/o/r/issues/{number}", "updatedAt": updated_at,
        "labels": {"pageInfo": {"hasNextPage": bool(labels_pages), "endCursor": f"lbl-{number}-1" if labels_pages else None}, "nodes": [{"name": name} for name in (labels or [])]},
        "blockedBy": {"pageInfo": {"hasNextPage": bool(blocked_pages), "endCursor": f"blk-{number}-1" if blocked_pages else None}, "nodes": [{"number": n, "state": s} for n, s in (blocked_by or [])]},
        "_labels_pages": labels_pages or [], "_blocked_pages": blocked_pages or [],
    }


def _pr_node(
    number: int, *, state: str = "OPEN", title: str | None = None, body: str = "",
    labels: list[str] | None = None, updated_at: str = "2027-01-01T10:00:00Z",
    is_draft: bool = False, base_ref: str = "main",
) -> dict:
    return {
        "number": number, "state": state, "title": title if title is not None else f"pr {number}",
        "body": body, "url": f"https://github.test/o/r/pull/{number}", "updatedAt": updated_at,
        "isDraft": is_draft, "baseRefName": base_ref,
        "labels": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"name": name} for name in (labels or [])]},
    }


def _strip_private(node: dict) -> dict:
    return {k: v for k, v in node.items() if not k.startswith("_")}


class FakeGraphQLGitHub:
    """In-memory GraphQL double mirroring GitHub's issues/PRs connections and rateLimit envelope."""

    def __init__(self, issues: list[dict] | None = None, prs: list[dict] | None = None, *, cost: int = 1):
        self.issues = {row["number"]: row for row in (issues or [])}
        self.prs = {row["number"]: row for row in (prs or [])}
        self.calls: list[tuple[str, dict]] = []
        self.cost = cost
        self.remaining = 5000
        self.page_size = 100
        self.delay = 0.0

    def _paginate(self, rows: list[dict], after: str | None) -> tuple[list[dict], dict]:
        start = int(after) if after is not None else 0
        chunk = rows[start : start + self.page_size]
        end = start + len(chunk)
        has_next = end < len(rows)
        return [_strip_private(row) for row in chunk], {"hasNextPage": has_next, "endCursor": str(end) if has_next else None}

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        import time

        if self.delay:
            time.sleep(self.delay)
        vars_ = dict(variables or {})
        self.calls.append((query, vars_))
        self.remaining -= self.cost
        rate = {"cost": self.cost, "remaining": self.remaining}
        if "labels(first: 100" in query:
            num = int(vars_["number"])
            extra = self.issues[num]["_labels_pages"][0] if num in self.issues else []
            return {
                "repository": {
                    "issue": {
                        "labels": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [{"name": n} for n in extra],
                        }
                    }
                },
                "rateLimit": rate,
            }
        if "blockedBy(first: 100" in query:
            num = int(vars_["number"])
            extra = self.issues[num]["_blocked_pages"][0]
            return {
                "repository": {
                    "issue": {
                        "blockedBy": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [{"number": n, "state": s} for n, s in extra],
                        }
                    }
                },
                "rateLimit": rate,
            }
        if "issues(" in query:
            all_issues = sorted(self.issues.values(), key=lambda r: (r["updatedAt"], r["number"]))
            if "since:" in query:
                since = vars_["since"]
                selected = [row for row in all_issues if row["updatedAt"] >= since]
            else:
                selected = [row for row in all_issues if row["state"] == "OPEN"]
            nodes, page_info = self._paginate(selected, vars_.get("after"))
            repo: dict = {"issues": {"pageInfo": page_info, "nodes": nodes}}
            if vars_.get("includeLatest"):
                repo["latestIssue"] = {"nodes": [{"updatedAt": all_issues[-1]["updatedAt"]}] if all_issues else []}
                all_prs = sorted(self.prs.values(), key=lambda r: (r["updatedAt"], r["number"]), reverse=True)
                repo["latestPr"] = {"nodes": [{"updatedAt": all_prs[0]["updatedAt"]}] if all_prs else []}
            return {"repository": repo, "rateLimit": rate}
        if "pullRequests(" in query:
            all_prs = sorted(self.prs.values(), key=lambda r: (r["updatedAt"], r["number"]), reverse=True)
            selected = [row for row in all_prs if row["state"] == "OPEN"] if "states: OPEN" in query else all_prs
            nodes, page_info = self._paginate(selected, vars_.get("after"))
            return {"repository": {"pullRequests": {"pageInfo": page_info, "nodes": nodes}}, "rateLimit": rate}
        raise AssertionError(f"unexpected query: {query}")


def test_cold_sync_writes_private_cache_outside_repo_and_delta_sync_skips_unchanged(tmp_path: Path):
    cache_root = tmp_path / "external-cache"
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(1, title="Auth fix", body="Fix login redirect loop", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(2, state="CLOSED", title="Old closed", updated_at="2027-01-01T11:00:00Z"),
        ],
        prs=[
            _pr_node(10, title="Docs PR", body="Refs #1", updated_at="2027-01-01T10:30:00Z"),
            _pr_node(9, state="MERGED", title="Older merged PR", updated_at="2027-01-01T09:00:00Z"),
        ],
    )

    first = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    cache_path = Path(first["cache_file"])
    assert first["mode"] == "cold"
    assert first["rebuilt"] is False
    assert first["open_items"] == 2
    assert first["fetched_issues"] == 1
    assert first["fetched_prs"] == 1
    assert cache_path.is_file()
    assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(cache_path.parent.stat().st_mode) == 0o700
    assert cache_root in cache_path.parents

    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    assert raw["issue_cursor"] == "2027-01-01T11:00:00Z"
    assert raw["pr_cursor"] == "2027-01-01T10:30:00Z"

    gh.calls.clear()
    second = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert second["mode"] == "delta"
    assert second["content_changes"] == 0
    assert second["closed_pruned"] == 0
    assert second["open_items"] == 2
    # Issue delta query uses filterBy.since without states: OPEN; PR delta stops before merged #9.
    assert "filterBy: {since: $since}" in gh.calls[0][0]
    assert "states: OPEN" not in gh.calls[0][0]
    assert second["fetched_issues"] == 1
    assert second["fetched_prs"] == 1


def _expected(index_out: dict) -> dict[int, str]:
    return {int(k): v for k, v in index_out["expected_hashes"].items()}


def _expected_arg(index_out: dict) -> str:
    return ",".join(f"{k}={v}" for k, v in sorted(index_out["expected_hashes"].items(), key=lambda kv: int(kv[0])))


def test_claim_toggle_keeps_content_hash_and_checked_pairs_intact(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(1, labels=["needs-operator"], body="A", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(2, labels=["ready-for-agent"], body="B", updated_at="2027-01-01T10:01:00Z"),
        ]
    )
    sync_cache(gh, repo="o/r", cache_dir=cache_root)
    idx = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    mark_checked("o/r", for_ids=(1,), expected_hashes=_expected(idx), mark_all=True, cache_dir=cache_root)

    # Another agent adds `claimed` and posts a claim comment -> updatedAt advances, content unchanged.
    gh.issues[2] = _issue_node(
        2, labels=["ready-for-agent", CLAIM_LABEL], body="B", updated_at="2027-01-01T10:05:00Z"
    )
    summary = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert summary["content_changes"] == 0
    assert summary["ignored_non_content"] >= 1
    assert summary["checked_pairs"] == 1
    index = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    assert index["to_check"] == []
    assert index["skipped_pairs"] == [{"a": 1, "b": 2}]
    assert "body" not in json.dumps(index["to_check"])


def test_content_change_closure_and_blocker_state_propagation_invalidate_only_affected_pairs(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(1, body="First", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(2, body="Second", blocked_by=[(4, "OPEN")], updated_at="2027-01-01T10:00:00Z"),
            _issue_node(3, body="Third", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(4, body="Blocker", updated_at="2027-01-01T10:00:00Z"),
        ]
    )
    sync_cache(gh, repo="o/r", cache_dir=cache_root)
    idx = build_index("o/r", for_ids=(1, 2, 3), cache_dir=cache_root)
    mark_checked("o/r", for_ids=(1, 2, 3), expected_hashes=_expected(idx), mark_all=True, cache_dir=cache_root)

    # Close blocker #4 without bumping #2's updatedAt; edit #3's body.
    gh.issues[4] = _issue_node(4, state="CLOSED", body="Blocker", updated_at="2027-01-01T10:10:00Z")
    gh.issues[3] = _issue_node(3, body="Third updated", updated_at="2027-01-01T10:11:00Z")
    summary = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert summary["closed_pruned"] == 1
    assert summary["content_changes"] == 2  # #3 edited + #2 blocked_by state propagated

    index_1 = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    assert [row["number"] for row in index_1["to_check"]] == [2, 3]
    assert index_1["skipped_pairs"] == []


def test_new_in_hand_item_still_compares_against_unchanged_items(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(1, body="Batch 1 item", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(2, body="Unchanged item B", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(3, body="Batch 2 item C", updated_at="2027-01-01T10:00:00Z"),
        ]
    )
    sync_cache(gh, repo="o/r", cache_dir=cache_root)
    idx = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    mark_checked("o/r", for_ids=(1,), expected_hashes=_expected(idx), mark_all=True, cache_dir=cache_root)

    index_c = build_index("o/r", for_ids=(3,), cache_dir=cache_root)
    assert [row["number"] for row in index_c["to_check"]] == [2]
    assert index_c["skipped_pairs"] == [{"a": 1, "b": 3}]


def test_index_is_compact_show_returns_body_and_search_finds_deep_match(tmp_path: Path):
    cache_root = tmp_path / "cache"
    long_body = ("intro text " * 40) + "unique-needle-token " + ("trailing text " * 20)
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(1, title="In hand", body="Check this", updated_at="2027-01-01T10:00:00Z"),
            _issue_node(2, title="Unrelated title", body=long_body, labels=["needs-operator", CLAIM_LABEL]),
        ]
    )
    sync_cache(gh, repo="o/r", cache_dir=cache_root)

    index = build_index("o/r", for_ids=(1,), excerpt_chars=80, cache_dir=cache_root)
    row = index["to_check"][0]
    assert "body" not in row
    assert CLAIM_LABEL not in row["labels"]
    assert row["excerpt"].endswith("...")
    assert len(row["excerpt"]) <= 80

    matches = search_items("o/r", query="UNIQUE-NEEDLE-TOKEN", cache_dir=cache_root)
    assert [m["number"] for m in matches["matches"]] == [2]
    assert "unique-needle-token" in matches["matches"][0]["snippet"]

    shown = show_items("o/r", ids=(2,), cache_dir=cache_root)
    assert shown["items"][0]["body"] == long_body


def test_corrupt_cache_and_refresh_rebuild_and_overflow_pages_are_fetched(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[
            _issue_node(
                1,
                labels=["l1"],
                labels_pages=[["l2", "l3"]],
                blocked_by=[(2, "OPEN")],
                blocked_pages=[[(3, "OPEN")]],
            ),
            _issue_node(2),
            _issue_node(3),
        ]
    )
    first = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    cache_path = Path(first["cache_file"])
    shown = show_items("o/r", ids=(1,), cache_dir=cache_root)
    assert shown["items"][0]["labels"] == ["l1", "l2", "l3"]
    assert shown["items"][0]["blocked_by"] == [{"number": 2, "state": "OPEN"}, {"number": 3, "state": "OPEN"}]

    cache_path.write_text("{not-json", encoding="utf-8")
    rebuilt = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert rebuilt["mode"] == "cold"
    assert rebuilt["rebuilt"] is True

    refreshed = sync_cache(gh, repo="o/r", cache_dir=cache_root, refresh=True)
    assert refreshed["mode"] == "cold"
    assert refreshed["rebuilt"] is True


def test_concurrent_sync_serializes_and_writes_valid_private_json(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(issues=[_issue_node(1, body="One"), _issue_node(2, body="Two")])
    gh.delay = 0.02
    results: list[dict] = []
    errors: list[Exception] = []

    def run_sync():
        try:
            results.append(sync_cache(gh, repo="o/r", cache_dir=cache_root))
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=run_sync) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(results) == 4
    cache_path = cache_dir_for_repo("o/r", cache_root) / "cache.json"
    assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600
    assert len(json.loads(cache_path.read_text(encoding="utf-8"))["items"]) == 2


def test_cli_conflict_cache_works_without_thread_id_and_validates_inputs(tmp_path: Path, capsys):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(issues=[_issue_node(1, body="A"), _issue_node(2, body="B")])

    missing = main(["conflict-cache", "index", "--repo", "o/r", "--for", "1"], environ={}, cache_dir=cache_root)
    assert missing == 2
    assert "conflict-cache sync" in capsys.readouterr().err
    assert not cache_dir_for_repo("o/r", cache_root).exists()

    assert main(["conflict-cache", "sync", "--repo", "o/r"], environ={}, gh_factory=lambda _r: gh, cache_dir=cache_root) == 0
    sync_out = json.loads(capsys.readouterr().out)
    assert sync_out["open_items"] == 2

    assert main(["conflict-cache", "index", "--repo", "o/r", "--for", "1,2"], environ={}, cache_dir=cache_root) == 0
    idx_out = json.loads(capsys.readouterr().out)
    assert main(
        ["conflict-cache", "mark-checked", "--repo", "o/r", "--for", "1,2", "--all", "--expected-hashes", _expected_arg(idx_out)],
        environ={},
        cache_dir=cache_root,
    ) == 0
    mark_out = json.loads(capsys.readouterr().out)
    assert mark_out["recorded_pairs"] == 1
    assert mark_out["skipped_stale"] == []

    assert main(["conflict-cache", "index", "--repo", "o/r", "--for", "1"], environ={}, cache_dir=cache_root) == 0
    assert json.loads(capsys.readouterr().out)["to_check"] == []

    bad = main(["conflict-cache", "sync", "--repo", "../escape"], environ={}, gh_factory=lambda _r: gh, cache_dir=cache_root)
    assert bad == 2
    assert "invalid repository name" in capsys.readouterr().err


def test_content_hash_ignores_claim_label_and_order():
    base = {"kind": "issue", "state": "open", "title": "T", "body": "B", "labels": ["b", "a"], "blocked_by": []}
    with_claim = {**base, "labels": ["a", CLAIM_LABEL, "b"], "state": "OPEN"}
    assert content_hash(base) == content_hash(with_claim)
    changed_label = {**base, "labels": ["a", "b", "waiting-on-issue"]}
    assert content_hash(base) != content_hash(changed_label)


def test_gh_client_graphql_returns_data_and_raises_on_errors(monkeypatch: pytest.MonkeyPatch):
    def fake_run(cmd, input, capture_output, text, check):
        assert cmd[:3] == ["gh", "api", "graphql"]
        body = json.loads(input)
        assert body["query"] == "{ viewer { login } }"
        return subprocess.CompletedProcess(cmd, 0, stdout='{"data": {"viewer": {"login": "bot"}}}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert GhClient("o/r").graphql("{ viewer { login } }") == {"viewer": {"login": "bot"}}

    def fake_error(cmd, input, capture_output, text, check):
        return subprocess.CompletedProcess(cmd, 0, stdout='{"errors": [{"message": "boom"}]}', stderr="")

    monkeypatch.setattr(subprocess, "run", fake_error)
    with pytest.raises(GhError, match="boom"):
        GhClient("o/r").graphql("{ bad }")

    with pytest.raises(UsageError):
        cache_dir_for_repo(".. /bad")


def test_conflict_check_cache_contract_is_aligned_across_docs_and_skills():
    root = Path(__file__).resolve().parents[2]
    contract = (root / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    listed = (root / ".agents/skills/list-operator-decisions/SKILL.md").read_text(encoding="utf-8")
    complete = (root / ".agents/skills/complete-pending-work/SKILL.md").read_text(encoding="utf-8")
    adr_0237 = (root / "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md").read_text(encoding="utf-8")
    adr_0254 = (root / "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md").read_text(encoding="utf-8")
    assert 'no "already checked" marker is kept' not in contract
    for text in (contract, listed, complete):
        assert "Conflict-Check Cache" in text
        assert "conflict-cache" in text
    assert "## Amendment: conflict-check cache and GraphQL delta-sync (2027-01-02)" in adr_0237
    assert "### Follow-up amendment (2027-01-02): conflict-check cache and GraphQL delta-sync" in adr_0254
    assert "BlockingAddedEvent" in contract and "BlockingAddedEvent" in adr_0237
    assert "--expected-hashes" in contract


def test_pr_only_repo_delta_sync_does_not_skip_older_updated_pr(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[],
        prs=[
            _pr_node(10, title="PR 10", body="v1", updated_at="2027-01-01T10:00:00Z"),
            _pr_node(11, title="PR 11", body="v1", updated_at="2027-01-01T10:00:00Z"),
        ],
    )
    first = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert first["open_items"] == 2
    gh.prs[10] = _pr_node(10, state="MERGED", title="PR 10", body="v1", updated_at="2027-01-01T10:05:00Z")
    gh.prs[11] = _pr_node(11, title="PR 11", body="v2", updated_at="2027-01-01T10:10:00Z")
    second = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert second["closed_pruned"] == 1
    assert second["open_items"] == 1
    assert show_items("o/r", ids=(11,), cache_dir=cache_root)["items"][0]["body"] == "v2"


def test_empty_repo_then_two_prs_caches_older_open_pr(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(issues=[], prs=[])
    assert sync_cache(gh, repo="o/r", cache_dir=cache_root)["open_items"] == 0
    gh.prs[10] = _pr_node(10, title="Older open PR", body="open", updated_at="2027-01-01T10:00:00Z")
    gh.prs[11] = _pr_node(11, state="MERGED", title="Newer merged PR", body="done", updated_at="2027-01-01T10:05:00Z")
    second = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert second["open_items"] == 1
    assert [row["number"] for row in show_items("o/r", ids=(10,), cache_dir=cache_root)["items"]] == [10]


def test_mark_checked_skips_items_changed_or_added_after_index(tmp_path: Path):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(
        issues=[_issue_node(1, body="A"), _issue_node(2, body="B", updated_at="2027-01-01T10:00:00Z")]
    )
    sync_cache(gh, repo="o/r", cache_dir=cache_root)
    inspected = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    # Intervening sync edits #2 and adds #3 while the first subagent is running.
    gh.issues[2] = _issue_node(2, body="B edited", updated_at="2027-01-01T10:05:00Z")
    gh.issues[3] = _issue_node(3, body="New C", updated_at="2027-01-01T10:06:00Z")
    sync_cache(gh, repo="o/r", cache_dir=cache_root)

    res = mark_checked("o/r", for_ids=(1,), expected_hashes=_expected(inspected), mark_all=True, cache_dir=cache_root)
    assert res["recorded_pairs"] == 0
    assert res["skipped_stale"] == [{"a": 1, "b": 2}, {"a": 1, "b": 3}]
    recheck = build_index("o/r", for_ids=(1,), cache_dir=cache_root)
    assert [row["number"] for row in recheck["to_check"]] == [2, 3]


@pytest.mark.parametrize("bad_patch", [{"schema_version": True}, {"issue_cursor": "2027-01-01T10:00:00"}])
def test_invalid_schema_or_naive_cursor_rebuilds_cleanly(tmp_path: Path, bad_patch: dict):
    cache_root = tmp_path / "cache"
    gh = FakeGraphQLGitHub(issues=[_issue_node(1, body="A")])
    first = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    cache_path = Path(first["cache_file"])
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    data.update(bad_patch)
    cache_path.write_text(json.dumps(data), encoding="utf-8")
    rebuilt = sync_cache(gh, repo="o/r", cache_dir=cache_root)
    assert rebuilt["mode"] == "cold"
    assert rebuilt["rebuilt"] is True
