"""`walk` with an omitted count claims every free eligible item; explicit counts still cap."""

from __future__ import annotations

import json

import pytest

from scripts.pending_work_claims import UsageError, main
from test_pending_work_claims import FakeGitHub, make_item, run_walk


def test_omitted_count_claims_every_free_ready_item_and_reports_held(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, minutes=0),
            make_item(2, minutes=1, labels=("ready-for-agent", "claimed")),
            make_item(3, minutes=2),
            make_item(4, labels=("blocked",), minutes=3),
            make_item(5, labels=("ready-for-agent", "only-live-verification", "claimed"), minutes=4),
            make_item(6, kind="pr", minutes=5),
            make_item(7, kind="pr", minutes=6, draft=True),
            make_item(8, kind="pr", minutes=7, base="release"),
            make_item(9, minutes=8, state="closed"),
            make_item(10, kind="pr", minutes=9),
        ]
    )

    result = run_walk(gh, tmp_path, count=None)

    assert result["count"] is None
    assert [row["number"] for row in result["claimed"]] == [10, 6, 3, 1]
    assert result["held"] == [2]
    assert gh.claimed_numbers() == {1, 2, 3, 5, 6, 10}


def test_omitted_count_open_selection_claims_every_free_item_and_skips_live_verification(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=("blocked",), minutes=0),
            make_item(2, labels=(), minutes=1),
            make_item(3, minutes=2),
            make_item(4, labels=("blocked", "claimed"), minutes=3),
            make_item(5, labels=("ready-for-agent", "only-live-verification"), minutes=4),
            make_item(6, kind="pr", minutes=5, body="Refs #5."),
            make_item(7, kind="pr", minutes=6, draft=True),
            make_item(8, kind="pr", minutes=7, base="release"),
        ]
    )

    result = run_walk(gh, tmp_path, select="open", count=None)

    assert result["count"] is None
    assert [row["number"] for row in result["claimed"]] == [6, 3, 2, 1]
    assert result["claimed"][0]["linked_issues"] == []
    assert result["held"] == [4]
    assert gh.claimed_numbers() == {1, 2, 3, 4, 6}


def test_omitted_count_claims_linked_groups_whole_for_queue_selections(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(30, minutes=1),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
            make_item(60, kind="pr", minutes=6, body="Refs #20 and #30."),
        ]
    )

    result = run_walk(gh, tmp_path, count=None, order="oldest")

    assert [row["number"] for row in result["claimed"]] == [20]
    assert result["claimed"][0]["linked_issues"] == [30]
    assert result["claimed"][0]["linked_prs"] == [50, 60]
    assert result["held"] == []
    assert gh.claimed_numbers() == {20, 30, 50, 60}


def test_omitted_count_reports_a_held_linked_group_and_claims_the_rest(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, minutes=0),
            make_item(21, minutes=1),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
            make_item(51, kind="pr", labels=("ready-for-agent", "claimed"), minutes=6, body="Refs #21."),
            make_item(60, minutes=2),
        ]
    )

    result = run_walk(gh, tmp_path, count=None)

    assert [row["number"] for row in result["claimed"]] == [50, 60]
    assert result["claimed"][0]["linked_issues"] == [20]
    assert sorted(result["held"]) == [21, 51]
    assert gh.claimed_numbers() == {20, 50, 51, 60}


@pytest.mark.parametrize("select", ["ready-for-agent", "open"])
def test_explicit_count_still_caps_queue_selections(tmp_path, select):
    gh = FakeGitHub([make_item(1, minutes=0), make_item(2, minutes=1), make_item(3, minutes=2)])

    result = run_walk(gh, tmp_path, select=select, count=2)

    assert result["count"] == 2
    assert [row["number"] for row in result["claimed"]] == [3, 2]
    assert gh.claimed_numbers() == {2, 3}


@pytest.mark.parametrize("select", ["ready-for-agent", "open"])
@pytest.mark.parametrize("count", [0, -1])
def test_queue_selections_refuse_a_non_positive_count_without_writing(tmp_path, select, count):
    gh = FakeGitHub([make_item(1)])

    with pytest.raises(UsageError, match="positive integer"):
        run_walk(gh, tmp_path, select=select, count=count)

    assert gh.writes() == []


def test_cli_refuses_a_non_positive_count_without_writing(tmp_path, capsys):
    gh = FakeGitHub([make_item(1)])

    code = main(
        ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--count", "0"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    assert code == 2
    assert "positive integer" in capsys.readouterr().err
    assert gh.writes() == []


@pytest.mark.parametrize(
    ("select", "expected"),
    [("ready-for-agent", [3, 2]), ("open", [3, 2, 1])],
)
def test_cli_walk_without_count_reports_null_count_and_claims_every_free_match(tmp_path, capsys, select, expected):
    gh = FakeGitHub(
        [
            make_item(1, labels=("blocked",), minutes=0),
            make_item(2, minutes=1),
            make_item(3, minutes=2),
        ]
    )

    code = main(
        ["walk", "--repo", "o/r", "--select", select],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["count"] is None
    assert [row["number"] for row in result["claimed"]] == expected
    assert gh.claimed_numbers() == set(expected)
