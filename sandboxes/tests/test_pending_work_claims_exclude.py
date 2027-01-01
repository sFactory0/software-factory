"""`walk --exclude-ids` and per-batch release behavior for `pending_work_claims`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, UsageError, claim_comment, main, release_own, walk
from scripts.pending_work_claims.model import claim_owner
from test_pending_work_claims import CLAIMED_AT, FakeGitHub, make_item, run_walk

RESULT_KEYS = {"select", "count", "order", "dry_run", "claimed", "held", "failed"}
DEPLOY_WAITING = ("waiting-for-deployment",)
DEPLOY_APPROVED = ("approved-action-pending",)


class CountingFakeGitHub(FakeGitHub):
    def __init__(self, items):
        super().__init__(items)
        self.open_reads = 0

    def open_items(self):
        self.open_reads += 1
        return super().open_items()


@pytest.mark.parametrize("select", ["open", "ready-for-agent", "deploy"])
def test_walk_exclude_ids_skips_items_and_linked_groups_and_omits_excluded_from_held(tmp_path: Path, select: str):
    if select == "deploy":
        items = [
            make_item(1, labels=(*DEPLOY_WAITING, CLAIM_LABEL), minutes=0),
            make_item(2, labels=DEPLOY_WAITING, minutes=1),
            make_item(3, labels=DEPLOY_WAITING, minutes=2),
            make_item(4, kind="pr", labels=DEPLOY_APPROVED, minutes=3, body="Refs #3."),
            make_item(5, labels=DEPLOY_WAITING, minutes=4),
            make_item(6, kind="pr", labels=DEPLOY_APPROVED, minutes=5, body="Refs #5."),
            make_item(7, labels=DEPLOY_WAITING, minutes=6),
            make_item(8, labels=(*DEPLOY_WAITING, CLAIM_LABEL), minutes=7),
        ]
    else:
        items = [
            make_item(1, labels=("ready-for-agent", CLAIM_LABEL), minutes=0),
            make_item(2, labels=("ready-for-agent",), minutes=1),
            make_item(3, labels=("ready-for-agent",), minutes=2),
            make_item(4, kind="pr", labels=("ready-for-agent",), minutes=3, body="Refs #3."),
            make_item(5, labels=("ready-for-agent",), minutes=4),
            make_item(6, kind="pr", labels=("ready-for-agent",), minutes=5, body="Refs #5."),
            make_item(7, labels=("ready-for-agent",), minutes=6),
            make_item(8, labels=("ready-for-agent", CLAIM_LABEL), minutes=7),
        ]
    gh = CountingFakeGitHub(items)
    # #1 is claimed by another thread and excluded; #2 is free and excluded; #3 is excluded so PR #4's group skips;
    # PR #6 is excluded so #5's group skips; #8 is claimed by another thread and NOT excluded so it stays in held.
    result = run_walk(gh, tmp_path, select=select, count=None, order="oldest", exclude_ids=(1, 2, 3, 6))

    assert set(result) == RESULT_KEYS
    assert [row["number"] for row in result["claimed"]] == [7]
    assert result["held"] == [8]
    assert result["failed"] == []
    assert 1 not in gh.comment_reads
    assert 8 not in gh.comment_reads
    assert gh.claimed_numbers() == {1, 7, 8}


@pytest.mark.parametrize(
    ("bad_ids", "match"),
    [
        ((0,), "--exclude-ids"),
        ((-1,), "--exclude-ids"),
        ((True,), "--exclude-ids"),
        ((False,), "--exclude-ids"),
        (("1",), "--exclude-ids"),
        ((1, 1), "duplicate"),
    ],
)
def test_walk_rejects_invalid_exclude_ids_before_lock_or_reads(tmp_path: Path, bad_ids: tuple, match: str):
    gh = CountingFakeGitHub([make_item(1, minutes=0)])

    with pytest.raises(UsageError, match=match):
        run_walk(gh, tmp_path, select="open", count=2, exclude_ids=bad_ids)

    assert not (tmp_path / "claim.lock").exists()
    assert gh.open_reads == 0
    assert gh.writes() == []


@pytest.mark.parametrize("raw_ids", ["", "0", "-1", "1,1", "abc", "1, 2"])
def test_cli_walk_rejects_invalid_exclude_ids_before_lock_or_gh(tmp_path: Path, capsys, raw_ids: str):
    def never_called(_repo: str):
        raise AssertionError("gh must not be called for invalid --exclude-ids")

    code = main(
        ["walk", "--repo", "o/r", "--select", "open", "--count", "2", "--exclude-ids", raw_ids],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=never_called,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert captured.err != ""
    assert not (tmp_path / "pending-work-claim.lock").exists()


def test_cli_walk_with_valid_exclude_ids_skips_excluded_items(tmp_path: Path, capsys):
    gh = CountingFakeGitHub([make_item(1, minutes=0), make_item(2, minutes=1), make_item(3, minutes=2)])

    code = main(
        ["walk", "--repo", "o/r", "--select", "open", "--order", "oldest", "--count", "2", "--exclude-ids", "1,3"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert code == 0
    assert captured.err == ""
    assert set(result) == RESULT_KEYS
    assert [row["number"] for row in result["claimed"]] == [2]
    assert result["held"] == []
    assert gh.claimed_numbers() == {2}


def test_released_parked_batch_excluded_from_next_walk_and_re_eligible_when_unblocked(tmp_path: Path):
    gh = CountingFakeGitHub(
        [
            make_item(1, minutes=0),
            make_item(2, minutes=1),
            make_item(3, minutes=2),
            make_item(4, minutes=3),
            make_item(5, minutes=4),
        ]
    )
    lock_path = tmp_path / "claim.lock"

    batch_1 = run_walk(gh, tmp_path, select="open", order="oldest", count=2)
    assert [row["number"] for row in batch_1["claimed"]] == [1, 2]
    assert gh.claimed_numbers() == {1, 2}

    released = release_own(gh, thread_id="t-me", issues=(1, 2), prs=(), lock_path=lock_path, poll_seconds=0.01)
    assert released == ["released #1", "released #2"]
    assert gh.claimed_numbers() == set()

    # Batch 2 excludes the released parked items so it advances to #3 and #4 instead of re-claiming #1 and #2.
    batch_2 = run_walk(gh, tmp_path, select="open", order="oldest", count=2, exclude_ids=(1, 2))
    assert [row["number"] for row in batch_2["claimed"]] == [3, 4]
    assert batch_2["held"] == []
    assert gh.claimed_numbers() == {3, 4}

    # If a later batch's merge/closure directly unblocks #2, removing #2 from exclude_ids lets the run claim it.
    batch_3 = run_walk(gh, tmp_path, select="open", order="oldest", count=2, exclude_ids=(1, 3, 4))
    assert [row["number"] for row in batch_3["claimed"]] == [2, 5]
    assert gh.claimed_numbers() == {2, 3, 4, 5}


def test_dry_run_respects_exclude_ids_without_lock_or_writes(tmp_path: Path):
    gh = CountingFakeGitHub(
        [
            make_item(1, labels=("ready-for-agent", CLAIM_LABEL), minutes=0),
            make_item(2, minutes=1),
            make_item(3, kind="pr", minutes=2, body="Refs #2."),
            make_item(4, minutes=3),
            make_item(5, minutes=4),
        ]
    )

    result = walk(
        gh,
        thread_id="t-me",
        select="open",
        count=2,
        order="oldest",
        exclude_ids=(1, 2),
        dry_run=True,
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert set(result) == RESULT_KEYS
    assert result["dry_run"] is True
    assert [row["number"] for row in result["claimed"]] == [4, 5]
    assert result["held"] == []
    assert gh.writes() == []
    assert not (tmp_path / "claim.lock").exists()


def test_claim_comment_names_batch_or_run_and_roundtrips_owner():
    text = claim_comment("t-me", CLAIMED_AT)
    assert "finishes that batch or its run, or when the operator asks for it." in text
    assert claim_owner(text) == "t-me"
