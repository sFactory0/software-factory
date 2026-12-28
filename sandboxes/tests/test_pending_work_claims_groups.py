"""Linked-group claiming for the pending-work claim helper: symmetric issue/PR groups, labels and atomicity."""

from __future__ import annotations

from test_pending_work_claims import CLAIMED_AT, FakeGitHub, make_item, run_walk

from scripts.pending_work_claims import CLAIM_LABEL, claim_comment, claim_named


def test_oldest_order_claims_older_issue_with_its_newer_linked_pr_as_one_group(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, kind="issue", minutes=0),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
        ]
    )

    result = run_walk(gh, tmp_path, count=2, order="oldest")

    assert [row["number"] for row in result["claimed"]] == [20]
    assert result["claimed"][0]["linked_issues"] == []
    assert result["claimed"][0]["linked_prs"] == [50]
    assert result["held"] == []
    assert gh.claimed_numbers() == {20, 50}
    assert gh.writes() == [
        ("add_label", 20),
        ("post_comment", 20),
        ("add_label", 50),
        ("post_comment", 50),
    ]
    for number in (20, 50):
        assert [body for _, body in gh.comments_by_number[number]] == [claim_comment("t-me", CLAIMED_AT)]


def test_linked_issue_pulls_open_main_non_draft_pr_regardless_of_label_and_excludes_verification_issues(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(21, labels=("ready-for-agent", "only-live-verification"), minutes=1),
            make_item(50, kind="pr", labels=("blocked",), minutes=5, body="Refs #20 and #21."),
            make_item(51, kind="pr", draft=True, minutes=6, body="Refs #20."),
            make_item(52, kind="pr", base="release", minutes=7, body="Refs #20."),
        ]
    )

    result = run_walk(gh, tmp_path, count=1, order="oldest")

    assert [row["number"] for row in result["claimed"]] == [20]
    assert result["claimed"][0]["linked_issues"] == []
    assert result["claimed"][0]["linked_prs"] == [50]
    assert gh.claimed_numbers() == {20, 50}
    assert gh.comments_by_number[50] and not gh.comments_by_number[21]


def test_live_verification_issue_never_pulls_a_naming_pr(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, labels=("ready-for-agent", "only-live-verification"), minutes=0),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
        ]
    )

    result = run_walk(gh, tmp_path, select="only-live-verification", count=None)

    assert [row["number"] for row in result["claimed"]] == [20]
    assert result["claimed"][0]["linked_prs"] == []
    assert gh.claimed_numbers() == {20}


def test_issue_named_by_multiple_prs_claims_all_their_linked_groups(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(21, minutes=1),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
            make_item(51, kind="pr", labels=("blocked",), minutes=6, body="Refs #20 and #21."),
        ]
    )

    result = run_walk(gh, tmp_path, count=1, order="oldest")

    assert [row["number"] for row in result["claimed"]] == [20]
    assert result["claimed"][0]["linked_issues"] == [21]
    assert result["claimed"][0]["linked_prs"] == [50, 51]
    assert gh.claimed_numbers() == {20, 21, 50, 51}


def test_linked_issue_is_held_when_its_linked_pr_is_already_claimed(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(50, kind="pr", labels=("ready-for-agent", CLAIM_LABEL), minutes=5, body="Refs #20."),
        ]
    )

    result = run_walk(gh, tmp_path, count=1, order="oldest")

    assert result["claimed"] == []
    assert sorted(result["held"]) == [20, 50]
    assert gh.claimed_numbers() == {50}
    assert gh.writes() == []
    assert gh.comments_by_number[20] == []


def test_linked_group_write_failure_rolls_back_every_member(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(21, minutes=1),
            make_item(50, kind="pr", minutes=5, body="Refs #20 and #21."),
        ],
        failing_comments=frozenset({50}),
    )

    result = run_walk(gh, tmp_path, count=1, order="oldest")

    assert result["claimed"] == []
    assert [row["number"] for row in result["failed"]] == [20]
    assert gh.claimed_numbers() == set()
    assert all(rows == [] for rows in gh.comments_by_number.values())
    assert all(item.labels == frozenset({"ready-for-agent"}) for item in gh.items.values())


def test_claim_named_on_an_issue_claims_the_linked_pr_group(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20),
            make_item(21),
            make_item(50, kind="pr", labels=("blocked",), body="Refs #20 and #21."),
        ]
    )

    lines = claim_named(
        gh,
        thread_id="t-me",
        issues=(20,),
        prs=(),
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert lines == ["claimed #20"]
    assert gh.claimed_numbers() == {20, 21, 50}
    assert all(len(gh.comments_by_number[number]) == 1 for number in (20, 21, 50))
