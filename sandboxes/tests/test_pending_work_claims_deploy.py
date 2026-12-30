"""`walk --select deploy`: the combined deploy claim set with a run-wide count cap and linked groups.

The GitHub fake, item builder and walk helper are the ones in test_pending_work_claims.
"""

from __future__ import annotations

import json

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, UsageError, main
from test_pending_work_claims import FakeGitHub, make_item, run_walk

WAITING = ("blocked", "waiting-for-deployment")
APPROVED = ("blocked", "approved-action-pending")


def walk_deploy(gh: FakeGitHub, tmp_path, count: int | None = None, **kwargs):
    return run_walk(gh, tmp_path, select="deploy", count=count, **kwargs)


def test_claims_waiting_issues_and_approved_items_but_no_operator_or_plain_decision_item(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=1),
            make_item(2, labels=("ready-for-agent", "approved-action-pending"), minutes=2),
            make_item(3, kind="pr", labels=APPROVED, minutes=3),
            make_item(4, labels=(*WAITING, CLAIM_LABEL), minutes=4),
            make_item(5, kind="pr", labels=WAITING, minutes=5),  # a pre-merge check cannot wait on a deployment of main
            make_item(6, labels=("blocked", "needs-operator-action"), minutes=6),
            make_item(7, labels=(*APPROVED, "needs-operator-decision"), minutes=7),
            make_item(8, labels=("blocked", "needs-operator-decision"), minutes=8),  # an open question, not an approved action
            make_item(9, labels=WAITING, state="closed", minutes=9),
            make_item(10, kind="pr", labels=APPROVED, draft=True, minutes=10),
            make_item(11, kind="pr", labels=APPROVED, base="release", minutes=11),
            make_item(12, labels=("ready-for-agent",), minutes=12),
        ]
    )

    result = walk_deploy(gh, tmp_path)

    assert [row["number"] for row in result["claimed"]] == [3, 7, 2, 1]
    assert result["held"] == [4]
    assert gh.claimed_numbers() == {1, 2, 3, 4, 7}


@pytest.mark.parametrize(
    ("order", "count", "expected"),
    [
        (None, 2, [50, 3]),
        (None, 3, [50, 3, 2]),
        ("oldest", 2, [50, 1]),
        ("oldest", None, [50, 1, 2, 3]),
    ],
)
def test_count_caps_combined_deploy_sets_with_deterministic_order(tmp_path, order, count, expected):
    gh = FakeGitHub(
        [
            make_item(1, labels=WAITING, minutes=0),
            make_item(2, labels=("ready-for-agent", "approved-action-pending"), minutes=1),
            make_item(50, kind="pr", labels=APPROVED, minutes=2),
            make_item(3, labels=WAITING, minutes=3),
        ]
    )

    result = walk_deploy(gh, tmp_path, count=count, **({} if order is None else {"order": order}))

    assert result["count"] == count
    assert [row["number"] for row in result["claimed"]] == expected
    assert gh.claimed_numbers() == set(expected)


@pytest.mark.parametrize("count", [0, -1])
def test_deploy_selection_refuses_a_non_positive_count_without_writing(tmp_path, count):
    gh = FakeGitHub([make_item(1, labels=WAITING)])

    with pytest.raises(UsageError, match="positive integer"):
        walk_deploy(gh, tmp_path, count=count)

    assert gh.writes() == []


def test_deploy_linked_group_counts_as_one_selection_and_stays_atomic(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, labels=WAITING, minutes=0),
            make_item(21, labels=("ready-for-agent", "approved-action-pending"), minutes=1),
            make_item(50, kind="pr", labels=APPROVED, minutes=5, body="Refs #20."),
            make_item(51, kind="pr", labels=APPROVED, minutes=6, body="Refs #21."),
        ]
    )

    first = walk_deploy(gh, tmp_path, count=1, dry_run=True)
    assert [row["number"] for row in first["claimed"]] == [51]
    assert first["claimed"][0]["linked_issues"] == [21]

    second = walk_deploy(gh, tmp_path, count=2)
    assert {
        row["number"]: (row["linked_issues"], row["linked_prs"])
        for row in second["claimed"]
    } == {51: ([21], []), 50: ([20], [])}
    assert gh.claimed_numbers() == {20, 21, 50, 51}
    assert gh.writes() == [
        ("add_label", 51),
        ("post_comment", 51),
        ("add_label", 21),
        ("post_comment", 21),
        ("add_label", 50),
        ("post_comment", 50),
        ("add_label", 20),
        ("post_comment", 20),
    ]


def test_deploy_holds_a_group_when_a_linked_member_is_already_claimed(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, labels=(*WAITING, CLAIM_LABEL), minutes=0),
            make_item(50, kind="pr", labels=APPROVED, minutes=5, body="Refs #20."),
        ]
    )

    result = walk_deploy(gh, tmp_path)

    assert result["claimed"] == []
    assert sorted(result["held"]) == [20, 50]
    assert gh.claimed_numbers() == {20}
    assert gh.writes() == []


def test_cli_walk_deploy_with_count_prints_json_and_claims_combined_set(tmp_path, capsys):
    gh = FakeGitHub([make_item(1, labels=WAITING, minutes=0), make_item(2, labels=APPROVED, minutes=1)])

    code = main(
        ["walk", "--repo", "o/r", "--select", "deploy", "--count", "1"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["select"] == "deploy"
    assert result["count"] == 1
    assert [row["number"] for row in result["claimed"]] == [2]
    assert gh.claimed_numbers() == {2}
