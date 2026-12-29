"""`walk --select approved-action-pending`: every free item holding an approved action that has not run yet.

An approval is an operator decision answered in `create-pending-work`; only the approved
label is claimed here, never a plain `needs-operator-decision` item.
The GitHub fake, item builder and walk helper are the ones in test_pending_work_claims.
"""

from __future__ import annotations

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, UsageError
from test_pending_work_claims import FakeGitHub, make_item, run_walk

WAITING = ("blocked", "approved-action-pending")


def walk_approved_action_pending(gh: FakeGitHub, tmp_path, count: int | None = None):
    return run_walk(gh, tmp_path, select="approved-action-pending", count=count)


def test_claims_every_free_labeled_issue_and_pr_but_no_verification_issue_or_plain_decision(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=1),
            make_item(2, labels=("ready-for-agent", "approved-action-pending"), minutes=2),
            make_item(3, kind="pr", labels=WAITING, minutes=3),
            make_item(4, labels=(*WAITING, CLAIM_LABEL), minutes=4),
            make_item(5, labels=(*WAITING, "only-live-verification"), minutes=5),
            make_item(6, labels=("blocked", "needs-operator-decision"), minutes=6),  # an open question, not an approval
            make_item(7, labels=WAITING, state="closed", minutes=7),
            make_item(8, kind="pr", labels=WAITING, draft=True, minutes=8),
        ]
    )

    result = walk_approved_action_pending(gh, tmp_path)

    assert sorted(row["number"] for row in result["claimed"]) == [1, 2, 3]
    assert result["held"] == [4]
    assert gh.claimed_numbers() == {1, 2, 3, 4}


def test_refuses_a_count_without_writing(tmp_path):
    gh = FakeGitHub([make_item(1, labels=WAITING)])

    with pytest.raises(UsageError, match="takes no --count"):
        walk_approved_action_pending(gh, tmp_path, count=1)

    assert gh.writes() == []
