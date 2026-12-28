"""Failure reporting for the pending-work claim helper: rollback, structured results and exit codes."""

from __future__ import annotations

import json

from test_pending_work_claims import CLAIMED_AT, FakeGitHub, make_item, run_walk

from scripts.pending_work_claims import CLAIM_LABEL, GhError, claim_comment, claim_named, main

RESULT_KEYS = {"select", "count", "order", "dry_run", "claimed", "held", "failed"}


def test_non_gh_error_in_claim_group_rolls_back_its_label_and_is_reported(tmp_path):
    gh = FakeGitHub([make_item(10, minutes=5)], comment_errors={10: RuntimeError("boom")})

    result = run_walk(gh, tmp_path, count=1)

    assert result["claimed"] == []
    assert [row["number"] for row in result["failed"]] == [10]
    assert "boom" in result["failed"][0]["error"]
    assert gh.writes() == [("add_label", 10), ("remove_label", 10)]
    assert gh.items[10].labels == frozenset({"ready-for-agent"})
    assert gh.comments_by_number[10] == []


def test_failure_after_one_successful_claim_reports_first_claimed_and_second_failed(tmp_path):
    gh = FakeGitHub(
        [make_item(1, minutes=0), make_item(2, minutes=1)],
        comment_errors={1: RuntimeError("boom")},
    )

    result = run_walk(gh, tmp_path, count=2)

    assert set(result) == RESULT_KEYS
    assert [row["number"] for row in result["claimed"]] == [2]
    assert result["claimed"][0]["linked_issues"] == []
    assert result["claimed"][0]["linked_prs"] == []
    assert [row["number"] for row in result["failed"]] == [1]
    assert result["held"] == []
    assert gh.claimed_numbers() == {2}
    assert [body for _, body in gh.comments_by_number[2]] == [claim_comment("t-me", CLAIMED_AT)]
    assert gh.items[1].labels == frozenset({"ready-for-agent"})
    assert gh.comments_by_number[1] == []


def test_rollback_failure_reports_leftover_labeled_item_in_the_error(tmp_path):
    gh = FakeGitHub(
        [make_item(10, minutes=5)],
        comment_errors={10: RuntimeError("boom")},
        remove_label_errors={10: GhError("unlabel refused")},
    )

    result = run_walk(gh, tmp_path, count=1)

    assert result["claimed"] == []
    assert [row["number"] for row in result["failed"]] == [10]
    assert "rollback incomplete, still labeled #10" in result["failed"][0]["error"]
    assert CLAIM_LABEL in gh.items[10].labels
    assert gh.comments_by_number[10] == []


def test_cli_walk_prints_result_json_and_exits_one_on_internal_failure(tmp_path, capsys):
    gh = FakeGitHub(
        [make_item(1, minutes=0), make_item(2, minutes=1)],
        comment_errors={1: RuntimeError("boom")},
    )

    code = main(
        ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--count", "2"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert code == 1
    assert captured.err == ""
    assert set(result) == RESULT_KEYS
    assert [row["number"] for row in result["claimed"]] == [2]
    assert [row["number"] for row in result["failed"]] == [1]
    assert gh.claimed_numbers() == {2}


def test_claim_named_reports_non_gh_error_after_an_earlier_claim(tmp_path):
    gh = FakeGitHub(
        [make_item(12), make_item(13)],
        comment_errors={13: RuntimeError("boom")},
    )

    lines = claim_named(
        gh,
        thread_id="t-me",
        issues=(12, 13),
        prs=(),
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert lines[0] == "claimed #12"
    assert lines[1].startswith("failed #13: ") and "boom" in lines[1]
    assert gh.claimed_numbers() == {12}
    assert gh.comments_by_number[13] == []
