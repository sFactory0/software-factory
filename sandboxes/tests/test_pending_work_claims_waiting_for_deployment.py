"""`walk --select waiting-for-deployment`: every free issue waiting on a deployment, ready or blocked.

The GitHub fake, item builder and walk helper are the ones in test_pending_work_claims.
"""

from __future__ import annotations

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, UsageError
from test_pending_work_claims import FakeGitHub, make_item, run_walk

WAITING = ("blocked", "waiting-for-deployment")


def walk_waiting_for_deployment(gh: FakeGitHub, tmp_path, count: int | None = None):
    return run_walk(gh, tmp_path, select="waiting-for-deployment", count=count)


def test_claims_every_free_waiting_issue_ready_or_blocked_and_no_pr_or_legacy_issue(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=1),
            make_item(2, labels=("ready-for-agent", "waiting-for-deployment"), minutes=2),
            make_item(3, kind="pr", labels=WAITING, minutes=3),  # a pre-merge check cannot wait on a deployment of main
            make_item(4, labels=(*WAITING, CLAIM_LABEL), minutes=4),
            make_item(5, labels=(*WAITING, "only-live-verification"), minutes=5),
            make_item(6, labels=("blocked",), minutes=6),
            make_item(7, labels=WAITING, state="closed", minutes=7),
        ]
    )

    result = walk_waiting_for_deployment(gh, tmp_path)

    assert sorted(row["number"] for row in result["claimed"]) == [1, 2]
    assert result["held"] == [4]
    assert gh.claimed_numbers() == {1, 2, 4}


def test_ready_selection_skips_a_waiting_issue(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=1),
            make_item(2, labels=("ready-for-agent",), minutes=2),
        ]
    )

    result = run_walk(gh, tmp_path, select="ready-for-agent", count=2)

    assert [row["number"] for row in result["claimed"]] == [2]


def test_refuses_a_count_without_writing(tmp_path):
    gh = FakeGitHub([make_item(1, labels=WAITING)])

    with pytest.raises(UsageError, match="takes no --count"):
        walk_waiting_for_deployment(gh, tmp_path, count=1)

    assert gh.writes() == []
