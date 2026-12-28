"""`walk --select needs-operator-action`: every free item waiting on an operator action, apart from Live Verification Issues.

The GitHub fake, item builder and walk helper are the ones in test_pending_work_claims.
"""

from __future__ import annotations

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, UsageError
from test_pending_work_claims import FakeGitHub, make_item, run_walk

WAITING = ("blocked", "needs-operator-action")


def walk_needs_operator_action(gh: FakeGitHub, tmp_path, count: int | None = None):
    return run_walk(gh, tmp_path, select="needs-operator-action", count=count)


def test_claims_every_free_labeled_issue_and_pr_whatever_its_state_but_no_verification_issue(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=1),
            make_item(2, labels=("ready-for-agent", "needs-operator-action"), minutes=2),
            make_item(3, kind="pr", labels=WAITING, minutes=3),
            make_item(4, labels=(*WAITING, CLAIM_LABEL), minutes=4),
            make_item(5, labels=(*WAITING, "only-live-verification"), minutes=5),
            make_item(6, labels=("blocked",), minutes=6),
            make_item(7, labels=WAITING, state="closed", minutes=7),
            make_item(8, kind="pr", labels=WAITING, draft=True, minutes=8),
        ]
    )

    result = walk_needs_operator_action(gh, tmp_path)

    assert sorted(row["number"] for row in result["claimed"]) == [1, 2, 3]
    assert result["held"] == [4]
    assert gh.claimed_numbers() == {1, 2, 3, 4}


def test_claims_linked_groups_whole_and_skips_a_group_another_run_holds(tmp_path):
    gh = FakeGitHub(
        [
            make_item(50, kind="pr", labels=WAITING, minutes=1, body="Refs #20 and #21."),
            make_item(20, labels=WAITING, minutes=9),  # newer than its PRs, still claimed in a PR's group
            make_item(21, labels=("ready-for-agent",), minutes=2),
            make_item(51, kind="pr", labels=WAITING, minutes=3, body="Refs #20."),  # shares an issue with #50 and is newer
            make_item(30, labels=("ready-for-agent", CLAIM_LABEL), minutes=4),
            make_item(52, kind="pr", labels=WAITING, minutes=5, body="Refs #30."),
        ]
    )

    result = walk_needs_operator_action(gh, tmp_path)

    assert {row["number"]: (row["linked_issues"], row["linked_prs"]) for row in result["claimed"]} == {
        51: ([20], []),
        50: ([21], []),
    }
    assert result["held"] == [52]
    assert gh.claimed_numbers() == {20, 21, 30, 50, 51}
    assert [len(gh.comments_by_number[number]) for number in (20, 21, 50, 51)] == [1, 1, 1, 1]


def test_refuses_a_count_without_writing(tmp_path):
    gh = FakeGitHub([make_item(1, labels=WAITING)])

    with pytest.raises(UsageError, match="takes no --count"):
        walk_needs_operator_action(gh, tmp_path, count=1)

    assert gh.writes() == []
